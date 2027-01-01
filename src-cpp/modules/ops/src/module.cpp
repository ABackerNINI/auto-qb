#include "auto_qb/ops/module.hpp"

#include <algorithm>
#include <chrono>
#include <ctime>
#include <nlohmann/json.hpp>
#include <thread>

namespace auto_qb::ops {

namespace {

constexpr double kSkipDriveTimeout = 30.0;
constexpr int kSkipMaxAttempts = 5;
constexpr double kSkipBackoff[] = {0.01, 0.02, 0.05, 0.05, 0.05};
constexpr std::size_t kResultCacheLimit = 64;

using Json = nlohmann::ordered_json;

std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

bool is_piece_checking(const std::string& state) {
    return state == "checkingDL" || state == "checkingUP";
}

// state_enum.is_checking 口径(含 qB 启动期 checkingResumeData 简历校验): 用于 recheck
// 快照互斥闸; 跳检生效证据闩仍用 is_piece_checking(排除 resume data 伪证据)。
bool is_state_checking(const std::string& state) {
    return state == "checkingDL" || state == "checkingUP" || state == "checkingResumeData";
}

bool is_stopped_state(const std::string& state) {
    const std::string lowered = lower_ascii(state);
    return lowered.find("stopp") != std::string::npos || lowered.find("paus") != std::string::npos;
}

std::string normalize_path(std::string path) {
    std::replace(path.begin(), path.end(), '\\', '/');
    std::string out;
    out.reserve(path.size());
    for (char c : path) {
        if (c == '/' && !out.empty() && out.back() == '/') continue;
        out.push_back(c);
    }
    while (out.size() > 1 && out.back() == '/') out.pop_back();
    return out;
}

std::string local_date_iso() {
    const std::time_t t = std::time(nullptr);
    std::tm tm{};
#if defined(_WIN32)
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char buf[16] = {0};
    std::strftime(buf, sizeof(buf), "%Y-%m-%d", &tm);
    return std::string(buf);
}

}  // namespace

const char* skip_phase_name(SkipPhase phase) {
    switch (phase) {
        case SkipPhase::Preparing:
            return "preparing";
        case SkipPhase::Deleting:
            return "deleting";
        case SkipPhase::Gone:
            return "gone";
        case SkipPhase::Adding:
            return "adding";
        case SkipPhase::Appeared:
            return "appeared";
        case SkipPhase::Finishing:
            return "finishing";
        case SkipPhase::Done:
            return "done";
        case SkipPhase::Failed:
            return "failed";
    }
    return "unknown";
}

OpsModule::OpsModule(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                     contracts::TorrentReadModel& torrents, OpsPort& ops)
    : config_(std::move(config)), torrents_(&torrents), ops_(&ops) {}

const char* OpsModule::module_name() { return "ops"; }

void OpsModule::set_clock(std::function<double()> clock) { clock_ = std::move(clock); }
void OpsModule::set_date_provider(std::function<std::string()> date_provider) {
    date_provider_ = std::move(date_provider);
}
void OpsModule::set_sleep(std::function<void(double)> sleep) { sleep_ = std::move(sleep); }
void OpsModule::set_group_providers(std::function<bool(const std::string&)> has_downloading,
                                    std::function<std::vector<std::string>(const std::string&)> members,
                                    std::function<bool(const std::string&, const std::string&)> same_mapping) {
    has_downloading_ = std::move(has_downloading);
    members_ = std::move(members);
    same_mapping_ = std::move(same_mapping);
}
void OpsModule::set_filelist_checker(
    std::function<std::optional<std::string>(const contracts::Torrent&)> checker) {
    filelist_checker_ = std::move(checker);
}
void OpsModule::set_protection_providers(std::function<bool(const std::string&)> write_pending,
                                         std::function<bool(const std::string&)> relocating) {
    write_pending_ = std::move(write_pending);
    relocating_ = std::move(relocating);
}

namespace {
// 批量聚合回执最长驻留: 落定后再保留 TTL 供前端轮询, 超时淘汰防长驻。
constexpr auto kBulkTtl = std::chrono::minutes(30);
}  // namespace

std::string OpsModule::register_skip_bulk(std::vector<std::string> hashes) {
    const std::string id = "bulk-" + std::to_string(next_bulk_id_++);
    SkipBulkSummary summary;
    {
        std::lock_guard<std::mutex> lk(bulk_mutex_);
        for (const auto& h : hashes) {
            if (h.empty()) continue;
            if (!bulk_by_hash_.emplace(h, id).second) continue;  // 已属另一批, 不重复计数
            summary.results[h] = SkipOutcome{};
            ++summary.pending;
        }
        prune_bulks_locked();
        bulks_[id] = std::move(summary);
    }
    return id;
}

std::optional<OpsModule::SkipBulkSummary> OpsModule::skip_bulk(const std::string& id) const {
    std::lock_guard<std::mutex> lk(bulk_mutex_);
    const auto it = bulks_.find(id);
    if (it == bulks_.end()) return std::nullopt;
    return it->second;
}

void OpsModule::prune_bulks() {
    std::lock_guard<std::mutex> lk(bulk_mutex_);
    prune_bulks_locked();
}

void OpsModule::prune_bulks_locked() {
    const auto now = std::chrono::steady_clock::now();
    for (auto it = bulks_.begin(); it != bulks_.end();) {
        if (it->second.settled && now - it->second.created_at > kBulkTtl) {
            for (const auto& [h, _] : it->second.results) bulk_by_hash_.erase(h);
            it = bulks_.erase(it);
        } else {
            ++it;
        }
    }
}

double OpsModule::now() const {
    if (clock_) return clock_();
    const auto tp = std::chrono::system_clock::now();
    return std::chrono::duration<double>(tp.time_since_epoch()).count();
}

std::string OpsModule::today() const { return date_provider_ ? date_provider_() : local_date_iso(); }

bool OpsModule::skip_checked_today(const std::string& hash) const {
    const auto it = state_.skip_check_day.find(hash);
    return it != state_.skip_check_day.end() && it->second == today();
}

std::vector<GateVerdict> OpsModule::skip_gates_detail(const std::string& hash,
                                                      const contracts::Torrent& torrent) {
    std::vector<GateVerdict> verdicts;
    const double progress = torrent.progress;
    if (skip_checked_today(hash)) {
        verdicts.push_back({"dedup", kGateBlocked, "今日已跳检过该种子(跨规则去重)"});
    }
    const bool paused_incomplete = is_stopped_state(torrent.state) && progress < 1.0;
    const bool evidence = is_piece_checking(torrent.state);
    auto g5 = [&]() {
        return GateVerdict{"G5", kGateForce,
                           "该种子正在全量校验(state=" + torrent.state +
                               "): 跳检会删除种子并使在途校验作废, 且不经其判决断言数据有效; "
                               "确知本轮校验无意义时方可强制"};
    };
    if (!paused_incomplete) {
        if (progress >= 1.0) {
            if (evidence) {
                verdicts.push_back(g5());
            } else {
                verdicts.push_back({"G3", kGateBlocked,
                                    "种子已完成(progress=" + std::to_string(progress) +
                                        "): 数据已通过哈希校验, 跳检无任何意义; 无需跳检"});
            }
        } else {
            verdicts.push_back({"G4", kGateBlocked,
                                "种子活跃中(state=" + torrent.state +
                                    "): 未暂停且未完成, 未验证块会被标有效并上传垃圾数据; 请先暂停再跳检"});
        }
    } else if (evidence) {
        verdicts.push_back(g5());
    }

    if (has_downloading_ && has_downloading_(hash)) {
        verdicts.push_back({"G6", kGateBlocked,
                            "组内有种子正在下载: 组内成员共享同一物理文件, 下载方正在写入, "
                            "跳检会把全部块标有效(脏数据); 请先暂停组内下载方再跳检"});
    }

    const std::vector<std::string> members = members_ ? members_(hash) : std::vector<std::string>{};
    for (const auto& other : members) {
        if (other == hash) continue;
        if (same_mapping_ && !same_mapping_(hash, other)) continue;
        const auto rec = torrents_->find(other);
        if (rec && is_piece_checking(rec->state)) {
            verdicts.push_back({"G7", kGateForce,
                                "同组种子 " + other.substr(0, std::min<std::size_t>(8, other.size())) +
                                    "正在全量校验(state=" + rec->state +
                                    "): 等其结束后再跳检; 强制跳检将不经其判决断言数据有效"});
            break;
        }
    }

    for (const auto& other : members) {
        if (other == hash || recheck_fail_count(other) <= 0) continue;
        const auto rec = torrents_->find(other);
        if (!rec || rec->progress >= 1.0) continue;  // read-only self-heal: no pop
        if (same_mapping_ && !same_mapping_(hash, other)) continue;
        verdicts.push_back({"G8", kGateBlocked,
                            "同组种子 " + other.substr(0, std::min<std::size_t>(8, other.size())) +
                                " 今日校验失败且文件映射一致, 共享数据已证实有问题, 禁止跳检; "
                                "请先对该组做 full-checking"});
        break;
    }

    if (self_recheck_failed_today(hash)) {
        verdicts.push_back({"G9", kGateForce,
                            "该种子今日校验失败 " + std::to_string(recheck_fail_count(hash)) +
                                " 次: 数据完整性未证实(含未开检/异常的噪声可能), 跳检将把未验证数据标为有效并上传; "
                                "确知失败为噪声时方可强制"});
    }

    if (0.0 < progress && progress < 1.0) {
        verdicts.push_back({"partial", kGateBlocked,
                            "部分下载的种子禁止跳检(progress=" + std::to_string(progress) +
                                "), 请改用 full-checking"});
    }

    const bool blocked = std::any_of(verdicts.begin(), verdicts.end(), [](const GateVerdict& v) {
        return v.cls == kGateBlocked;
    });
    if (!blocked && filelist_checker_) {
        std::optional<std::string> err;
        try {
            err = filelist_checker_(torrent);
        } catch (...) {
            err = "文件检查异常";
        }
        if (err.has_value() && !err->empty()) {
            std::string text = "跳检前置文件检查未通过: " + *err;
            if (err->rfind("路径不可判定", 0) == 0) text += "; 请修正 fs.path_map 配置后重试";
            verdicts.push_back({"filelist", kGateBlocked, text});
        }
    }
    return verdicts;
}

SkipPrecheck OpsModule::skip_check_precheck(const std::string& hash) {
    SkipPrecheck result;
    result.hash = hash;
    if (torrents_ == nullptr) {
        result.cls = kGateBlocked;
        result.reasons.push_back({"gone", kGateBlocked, "已不在客户端(可能已被删除), 无法跳检"});
        return result;
    }
    const auto torrent = torrents_->find(hash);
    if (!torrent) {
        result.cls = kGateBlocked;
        result.reasons.push_back({"gone", kGateBlocked, "已不在客户端(可能已被删除), 无法跳检"});
        return result;
    }
    result.name = torrent->name;
    result.reasons = skip_gates_detail(hash, *torrent);
    if (std::any_of(result.reasons.begin(), result.reasons.end(), [](const GateVerdict& v) {
            return v.cls == kGateBlocked;
        })) {
        result.cls = kGateBlocked;
    } else if (!result.reasons.empty()) {
        result.cls = kGateForce;
    } else {
        result.cls = kGateOk;
    }
    return result;
}

SkipOutcome OpsModule::blocked_outcome(const std::vector<GateVerdict>& verdicts, bool force,
                                       bool dry_run) const {
    SkipOutcome outcome;
    outcome.dry_run = dry_run;
    outcome.reasons = verdicts;
    if (verdicts.empty()) {
        outcome.ok = true;
        outcome.cls = kGateOk;
        return outcome;
    }
    for (const auto& v : verdicts) {
        if (force && v.cls == kGateForce) continue;
        if (v.gate == "dedup") {
            outcome.skipped = true;
            outcome.ok = false;
            outcome.cls = kGateBlocked;
            outcome.result = v.text;
            outcome.error = v.text;
        } else {
            outcome.ok = false;
            outcome.cls = v.cls;
            outcome.result = v.text;
            outcome.error = v.text;
        }
        return outcome;
    }
    outcome.ok = true;
    outcome.cls = kGateOk;
    return outcome;
}

SkipReaddOptions OpsModule::build_readd_options(const contracts::Torrent& torrent) const {
    SkipReaddOptions options;
    options.save_path = torrent.save_path;
    if (!torrent.category.empty()) options.category = torrent.category;
    if (!torrent.tags.empty()) options.tags.assign(torrent.tags.begin(), torrent.tags.end());
    options.up_limit = torrent.up_limit;
    options.dl_limit = torrent.dl_limit;
    options.seq_dl = torrent.seq_dl;
    options.ratio_limit = torrent.ratio_limit;
    options.seeding_time_limit = torrent.seeding_time_limit;
    options.inactive_seeding_time_limit = torrent.inactive_seeding_time_limit;
    options.share_limit_action = torrent.share_limit_action;
    options.share_limits_mode = torrent.share_limits_mode;
    const std::string save = normalize_path(torrent.save_path);
    const std::string content = normalize_path(torrent.content_path);
    if (!content.empty()) {
        if (content == save) {
            options.content_layout = "NoSubfolder";
        } else if (!torrent.name.empty() && content == save + "/" + normalize_path(torrent.name)) {
            options.content_layout = "Original";
        }
    }
    return options;
}

void OpsModule::clear_backup(const std::string& hash) {
    const auto it = state_.skip_check_backup.find(hash);
    if (it == state_.skip_check_backup.end()) return;
    const std::string path = it->second;
    state_.skip_check_backup.erase(it);
    persist_state_();
    if (ops_ != nullptr && !path.empty()) {
        try {
            ops_->remove_backup(path);
        } catch (...) {
        }
    }
}

void OpsModule::retry_job(SkipJob& job, const std::string& message, double now_seconds) {
    if (job.attempts >= kSkipMaxAttempts) {
        fail_job(job, message);
        return;
    }
    const int index = std::min(job.attempts, kSkipMaxAttempts - 1);
    job.next_run = now_seconds + kSkipBackoff[index];
    ++job.attempts;
}

void OpsModule::fail_job(SkipJob& job, const std::string& message) {
    const bool gone_phase = job.phase == SkipPhase::Gone;
    job.phase = SkipPhase::Failed;
    job.error = message;
    std::optional<bool> live;
    try {
        if (ops_ != nullptr) live = ops_->torrent_exists(job.hash);
    } catch (...) {
        live = std::nullopt;
    }
    if (!live.has_value()) {
        job.settled = true;  // unknown: keep backup, it may be the only recovery credential
        return;
    }
    if (*live) {
        if (gone_phase) {
            job.error = message + "; 删除可能仍会异步落地, .torrent 已备份: " + job.backup +
                        "(账本 skip_check_backup), 请按备份路径收尾";
        } else {
            clear_backup(job.hash);
            job.backup.clear();
        }
    }
    // !live: torrent gone; keep backup for manual re-add, caller can reconcile via backup ledger.
    job.settled = true;
}

void OpsModule::settle_job(SkipJob job) {
    SkipOutcome outcome;
    outcome.ok = job.phase == SkipPhase::Done;
    outcome.phase = skip_phase_name(job.phase);
    outcome.result = job.phase == SkipPhase::Done ? job.result : job.error;
    outcome.error = job.error;
    outcome.warning = job.warning;
    outcome.backup = job.backup;
    if (results_.size() >= kResultCacheLimit) results_.erase(results_.begin());
    results_[job.hash] = outcome;
    jobs_.erase(job.hash);

    // 批量聚合归桶(对齐 Python on_done): 终态只分 ok / failed, 门禁拒绝不建 job、不在本片。
    {
        std::lock_guard<std::mutex> lk(bulk_mutex_);
        const auto bulk_it = bulk_by_hash_.find(job.hash);
        if (bulk_it != bulk_by_hash_.end()) {
            const auto bulk = bulks_.find(bulk_it->second);
            if (bulk != bulks_.end()) {
                auto& summary = bulk->second;
                if (outcome.ok) ++summary.ok;
                else ++summary.failed;
                summary.results[job.hash] = outcome;
                if (summary.pending > 0) --summary.pending;
                if (summary.pending == 0) summary.settled = true;
            }
            bulk_by_hash_.erase(bulk_it);
        }
    }
}

void OpsModule::step_job(const std::string& hash, double now_seconds) {
    const auto it = jobs_.find(hash);
    if (it == jobs_.end()) return;
    SkipJob job = it->second;
    switch (job.phase) {
        case SkipPhase::Preparing: {
            std::optional<std::string> data;
            try {
                if (ops_ != nullptr) data = ops_->export_torrent(hash);
            } catch (...) {
                data = std::nullopt;
            }
            if (!data.has_value() || data->empty()) {
                fail_job(job, "导出 .torrent 失败, 种子可能已不在客户端");
                break;
            }
            job.data = *data;
            std::optional<std::string> backup;
            try {
                if (ops_ != nullptr) backup = ops_->save_backup(hash, job.data);
            } catch (...) {
                backup = std::nullopt;
            }
            if (!backup.has_value() || backup->empty()) {
                fail_job(job, "备份 .torrent 失败, 未删除任何数据");
                break;
            }
            job.backup = *backup;
            state_.skip_check_backup[hash] = *backup;
            persist_state_();
            job.phase = SkipPhase::Deleting;
            job.attempts = 0;
            job.next_run = now_seconds;
            break;
        }
        case SkipPhase::Deleting: {
            bool ok = false;
            try {
                if (ops_ != nullptr) ok = ops_->delete_torrent(hash);
            } catch (...) {
                ok = false;
            }
            if (!ok) {
                fail_job(job, "删除种子失败, 跳检中止");
                break;
            }
            job.phase = SkipPhase::Gone;
            job.attempts = 0;
            job.next_run = now_seconds;
            break;
        }
        case SkipPhase::Gone: {
            std::optional<bool> exists;
            try {
                if (ops_ != nullptr) exists = ops_->torrent_exists(hash);
            } catch (...) {
                exists = std::nullopt;
            }
            if (!exists.has_value()) {
                retry_job(job, "查询删除状态失败, 重试中", now_seconds);
            } else if (!*exists) {
                job.phase = SkipPhase::Adding;
                job.attempts = 0;
                job.next_run = now_seconds;
            } else {
                retry_job(job, "删除后种子仍在客户端, 放弃跳检(重加会撞已存在的种子)", now_seconds);
                if (!job.settled) {
                    try {
                        if (ops_ != nullptr) (void)ops_->delete_torrent(hash);  // idempotent delete retry
                    } catch (...) {
                    }
                }
            }
            break;
        }
        case SkipPhase::Adding: {
            bool ok = false;
            try {
                if (ops_ != nullptr) ok = ops_->add_torrent(hash, job.data, job.readd);
            } catch (...) {
                ok = false;
            }
            if (!ok) {
                fail_job(job, "重加种子失败, .torrent 已备份: " + job.backup + ", 请手动重加");
                break;
            }
            job.phase = SkipPhase::Appeared;
            job.attempts = 0;
            job.next_run = now_seconds;
            break;
        }
        case SkipPhase::Appeared: {
            std::optional<bool> exists;
            try {
                if (ops_ != nullptr) exists = ops_->torrent_exists(hash);
            } catch (...) {
                exists = std::nullopt;
            }
            if (!exists.has_value()) {
                retry_job(job, "查询重加状态失败, 重试中", now_seconds);
            } else if (*exists) {
                job.phase = SkipPhase::Finishing;
                job.next_run = now_seconds;
            } else {
                retry_job(job,
                          "重加后未确认到种子(客户端可能尚未处理完), 请检查客户端; .torrent 已备份: " +
                              job.backup + ", 请按备份路径收尾",
                          now_seconds);
                if (!job.settled) {
                    try {
                        if (ops_ != nullptr) (void)ops_->add_torrent(hash, job.data, job.readd);
                    } catch (...) {
                    }
                }
            }
            break;
        }
        case SkipPhase::Finishing: {
            if (job.source == "rule" && !job.has_reference) {
                job.warning = "高风险: rule 源跳检且无校验参照, 已确认数据完整性未经验证";
            }
            const auto cfg = config_ ? config_() : nullptr;
            const std::string skip_tag = cfg ? cfg->skip_checking_tag : "zSkipChecked";
            if (!skip_tag.empty() && !job.known_tags.contains(skip_tag)) {
                try {
                    if (ops_ != nullptr) (void)ops_->add_tags(hash, {skip_tag});
                } catch (...) {
                    // Tagging failure must not change the skip-check outcome.
                }
            }
            if (job.auto_start) {
                bool started = false;
                try {
                    if (ops_ != nullptr) started = ops_->start_torrent(hash);
                } catch (...) {
                    started = false;
                }
                if (!started) {
                    fail_job(job, "自动开始失败");
                    break;
                }
            }
            state_.skip_check_day[hash] = today();
            clear_backup(hash);
            job.backup.clear();
            persist_state_();
            job.result = job.auto_start ? "skip-checking 跳检完成并自动开始" : "skip-checking 跳检完成";
            job.phase = SkipPhase::Done;
            job.settled = true;
            break;
        }
        case SkipPhase::Done:
        case SkipPhase::Failed:
            job.settled = true;
            break;
    }
    if (job.settled) {
        settle_job(job);
    } else {
        jobs_[hash] = job;
    }
}

SkipOutcome OpsModule::skip_check(const std::string& hash, const SkipCheckRequest& request) {
    if (request.dry_run) {
        const auto pre = skip_check_precheck(hash);
        SkipOutcome outcome;
        outcome.dry_run = true;
        outcome.phase = "precheck";
        outcome.cls = pre.cls;
        outcome.reasons = pre.reasons;
        outcome.ok = pre.cls == kGateOk;
        if (!outcome.ok) {
            outcome.skipped = pre.cls == kGateBlocked && pre.reasons.size() == 1 &&
                              pre.reasons.front().gate == "gone";
            outcome.result = pre.reasons.empty() ? "" : pre.reasons.front().text;
            outcome.error = outcome.result;
        }
        return outcome;
    }
    if (torrents_ == nullptr || ops_ == nullptr) {
        SkipOutcome outcome;
        outcome.error = "ops 模块未初始化";
        outcome.result = outcome.error;
        return outcome;
    }
    const auto torrent = torrents_->find(hash);
    if (!torrent) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.phase = "failed";
        outcome.result = kSkipGoneMsg;
        outcome.error = kSkipGoneMsg;
        return outcome;
    }
    if (jobs_.contains(hash)) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.phase = skip_phase_name(jobs_.at(hash).phase);
        outcome.result = kSkipBusyMsg;
        outcome.error = kSkipBusyMsg;
        return outcome;
    }
    if (write_pending_ && write_pending_(hash)) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.result = "该种子有本程序下发状态尚未回流, 暂不跳检";
        outcome.error = outcome.result;
        return outcome;
    }
    if (relocating_ && relocating_(hash)) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.result = "该种子所在组正在迁移, 暂不跳检";
        outcome.error = outcome.result;
        return outcome;
    }
    const auto verdicts = skip_gates_detail(hash, *torrent);
    auto blocked = blocked_outcome(verdicts, request.force, false);
    if (!blocked.ok) return blocked;

    // Execution-only side effect: prune non-today skip_check_day records (read-only precheck
    // never reaches this path).
    const std::string today_value = today();
    bool pruned = false;
    for (auto it = state_.skip_check_day.begin(); it != state_.skip_check_day.end();) {
        if (it->second != today_value) {
            it = state_.skip_check_day.erase(it);
            pruned = true;
        } else {
            ++it;
        }
    }
    if (pruned) persist_state_();

    SkipJob job;
    job.hash = hash;
    job.source = request.source;
    job.auto_start = request.auto_start;
    job.has_reference = request.has_reference;
    job.phase = SkipPhase::Preparing;
    job.attempts = 0;
    job.started_at = now();
    job.next_run = job.started_at;
    job.readd = build_readd_options(*torrent);
    job.readd.auto_start = request.auto_start;
    job.known_tags = torrent->tags;
    jobs_[hash] = job;
    results_.erase(hash);

    const double deadline = now() + kSkipDriveTimeout;
    for (int iteration = 0; iteration < 10000; ++iteration) {
        const auto active = jobs_.find(hash);
        if (active == jobs_.end()) break;
        const double t = now();
        if (t >= active->second.next_run) {
            step_job(hash, t);
            continue;
        }
        if (t >= deadline) {
            SkipJob timed_out = active->second;
            fail_job(timed_out, "跳检执行超时(客户端未在期限内响应), 备份保留");
            settle_job(timed_out);
            break;
        }
        const double wait = std::min(active->second.next_run, deadline) - t;
        if (wait > 0) {
            if (sleep_) {
                sleep_(wait);
            } else {
                std::this_thread::sleep_for(std::chrono::duration<double>(wait));
            }
        }
    }
    if (const auto res = result_for(hash); res.has_value()) return *res;
    SkipOutcome pending;
    pending.phase = skip_phase_name(jobs_.at(hash).phase);
    pending.error = "跳检未在同步驱动内完成";
    pending.result = pending.error;
    return pending;
}

SkipOutcome OpsModule::submit_skip(const std::string& hash, const SkipCheckRequest& request) {
    if (request.dry_run) return skip_check(hash, request);
    if (torrents_ == nullptr || ops_ == nullptr) {
        SkipOutcome outcome;
        outcome.error = "ops 模块未初始化";
        outcome.result = outcome.error;
        return outcome;
    }
    const auto torrent = torrents_->find(hash);
    if (!torrent) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.phase = "failed";
        outcome.result = kSkipGoneMsg;
        outcome.error = kSkipGoneMsg;
        return outcome;
    }
    if (jobs_.contains(hash)) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.phase = skip_phase_name(jobs_.at(hash).phase);
        outcome.result = kSkipBusyMsg;
        outcome.error = kSkipBusyMsg;
        return outcome;
    }
    if (write_pending_ && write_pending_(hash)) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.result = "该种子有本程序下发状态尚未回流, 暂不跳检";
        outcome.error = outcome.result;
        return outcome;
    }
    if (relocating_ && relocating_(hash)) {
        SkipOutcome outcome;
        outcome.skipped = true;
        outcome.result = "该种子所在组正在迁移, 暂不跳检";
        outcome.error = outcome.result;
        return outcome;
    }
    const auto verdicts = skip_gates_detail(hash, *torrent);
    auto blocked = blocked_outcome(verdicts, request.force, false);
    if (!blocked.ok) return blocked;
    const std::string today_value = today();
    bool pruned = false;
    for (auto it = state_.skip_check_day.begin(); it != state_.skip_check_day.end();) {
        if (it->second != today_value) {
            it = state_.skip_check_day.erase(it);
            pruned = true;
        } else {
            ++it;
        }
    }
    if (pruned) persist_state_();
    SkipJob job;
    job.hash = hash;
    job.source = request.source;
    job.auto_start = request.auto_start;
    job.has_reference = request.has_reference;
    job.phase = SkipPhase::Preparing;
    job.attempts = 0;
    job.started_at = now();
    job.next_run = job.started_at;
    job.readd = build_readd_options(*torrent);
    job.readd.auto_start = request.auto_start;
    job.known_tags = torrent->tags;
    jobs_[hash] = job;
    results_.erase(hash);  // 新一轮提交后不再暴露上一轮的陈旧结果
    SkipOutcome pending;
    pending.ok = true;
    pending.phase = skip_phase_name(SkipPhase::Preparing);
    return pending;
}

std::size_t OpsModule::advance_due(double budget_ms, std::size_t budget_calls) {
    const double t = now();
    const double deadline = t + std::max(0.0, budget_ms) / 1000.0;
    std::vector<std::pair<double, std::string>> due;
    for (const auto& [hash, job] : jobs_) {
        if (!job.settled && job.next_run <= t) due.emplace_back(job.next_run, hash);
    }
    std::sort(due.begin(), due.end());
    std::size_t calls = 0;
    for (const auto& [next, hash] : due) {
        (void)next;
        if (calls >= budget_calls) break;
        step_job(hash, now());
        ++calls;
        if (budget_ms > 0 && now() > deadline) break;
    }
    return calls;
}

std::optional<SkipOutcome> OpsModule::result_for(const std::string& hash) const {
    const auto it = results_.find(hash);
    if (it == results_.end()) return std::nullopt;
    return it->second;
}

int OpsModule::recheck_fail_count(const std::string& hash) const {
    const auto it = state_.recheck_fails.find(hash);
    if (it == state_.recheck_fails.end()) return 0;
    return it->second.date == today() ? it->second.count : 0;
}

int OpsModule::bump_recheck_fail(const std::string& hash) {
    const std::string date_value = today();
    auto& rec = state_.recheck_fails[hash];
    if (rec.date != date_value) {
        rec.date = date_value;
        rec.count = 0;
    }
    ++rec.count;
    persist_state_();
    return rec.count;
}

bool OpsModule::self_recheck_failed_today(const std::string& hash) const {
    return recheck_fail_count(hash) > 0;
}

double OpsModule::recheck_cooldown_remaining(const std::string& hash, double window, double now_seconds) const {
    const auto it = state_.recheck_cooldowns.find(hash);
    if (it == state_.recheck_cooldowns.end()) return 0.0;
    const double remain = window - (now_seconds - it->second);
    return remain > 0.0 ? remain : 0.0;
}

void OpsModule::record_recheck_cooldown(const std::string& hash, double now_seconds) {
    state_.recheck_cooldowns[hash] = now_seconds;
    persist_state_();
}

void OpsModule::clear_recheck_cooldown(const std::string& hash) {
    state_.recheck_cooldowns.erase(hash);
    persist_state_();
}

RecheckPermission OpsModule::check_recheck_allowed(const std::string& source, const std::string& hash,
                                                   double cooldown_window, double now_seconds,
                                                   int max_daily_fails) const {
    // Protection policies only constrain automation (rule source), matching Python D1.
    if (source != "rule") return {true, ""};
    const double remain = recheck_cooldown_remaining(hash, cooldown_window, now_seconds);
    if (remain > 0.0) {
        return {false, "校验失败冷却中(剩余 " + std::to_string(static_cast<int>(remain + 0.999)) + " 秒)"};
    }
    const int fails = recheck_fail_count(hash);
    if (max_daily_fails > 0 && fails >= max_daily_fails) {
        return {false, "今日校验失败次数已达上限(" + std::to_string(max_daily_fails) + ")"};
    }
    return {true, ""};
}

RecheckRequest OpsModule::request_recheck(const std::string& source, const std::string& hash,
                                          double cooldown_window, int max_daily_fails) {
    if (hash.empty()) return {RecheckDecision::Blocked, "空 hash"};
    if (active_rechecks_.count(hash)) {
        return {RecheckDecision::SkippedInFlight, "校验已在途, 避免重复提交"};
    }
    const auto torrent = torrents_ ? torrents_->find(hash) : nullptr;
    if (torrent && is_state_checking(torrent->state)) {
        return {RecheckDecision::SkippedChecking, "校验中(checking), 跳过重复 recheck"};
    }
    const auto permit = check_recheck_allowed(source, hash, cooldown_window, now(), max_daily_fails);
    if (!permit.allowed) return {RecheckDecision::Blocked, permit.reason};
    active_rechecks_.insert(hash);
    return {RecheckDecision::Allowed, ""};
}

void OpsModule::release_recheck(const std::string& hash) { active_rechecks_.erase(hash); }

bool OpsModule::recheck_in_flight(const std::string& hash) const {
    return active_rechecks_.count(hash) > 0;
}

void OpsModule::set_state_slice(OpsStateSlice& state_slice) {
    state_slice_ = &state_slice;
    state_ = state_slice.get();  // 重启恢复: 从 ledger/内存切片读回上次落盘状态。
}

void OpsModule::persist_state_() {
    if (state_slice_) state_slice_->save(state_);
}

std::string serialize_ops_state(const OpsState& state) {
    Json day = Json::object();
    for (const auto& [hash, date] : state.skip_check_day) day[hash] = date;
    Json backup = Json::object();
    for (const auto& [hash, path] : state.skip_check_backup) backup[hash] = path;
    Json fails = Json::object();
    for (const auto& [hash, rec] : state.recheck_fails) {
        fails[hash] = Json{{"date", rec.date}, {"count", rec.count}};
    }
    Json cooldowns = Json::object();
    for (const auto& [hash, ts] : state.recheck_cooldowns) cooldowns[hash] = ts;
    Json root{{"skip_check_day", std::move(day)}, {"skip_check_backup", std::move(backup)},
              {"recheck_fails", std::move(fails)}, {"recheck_cooldowns", std::move(cooldowns)}};
    return root.dump();
}

OpsState parse_ops_state(const std::string& json_text) {
    OpsState state;
    Json root = Json::object();
    if (!json_text.empty()) {
        try {
            root = Json::parse(json_text);
        } catch (const Json::exception&) {
            return state;  // 损坏状态回退空态, 不阻断启动(对齐其它模块容错)。
        }
    }
    if (root.contains("skip_check_day") && root.at("skip_check_day").is_object()) {
        for (const auto& [hash, v] : root.at("skip_check_day").items()) {
            if (v.is_string()) state.skip_check_day[hash] = v.get<std::string>();
        }
    }
    if (root.contains("skip_check_backup") && root.at("skip_check_backup").is_object()) {
        for (const auto& [hash, v] : root.at("skip_check_backup").items()) {
            if (v.is_string()) state.skip_check_backup[hash] = v.get<std::string>();
        }
    }
    if (root.contains("recheck_fails") && root.at("recheck_fails").is_object()) {
        for (const auto& [hash, v] : root.at("recheck_fails").items()) {
            if (!v.is_object()) continue;
            RecheckFailRecord rec;
            if (v.contains("date") && v.at("date").is_string())
                rec.date = v.at("date").get<std::string>();
            if (v.contains("count") && v.at("count").is_number())
                rec.count = v.at("count").get<int>();
            state.recheck_fails[hash] = std::move(rec);
        }
    }
    if (root.contains("recheck_cooldowns") && root.at("recheck_cooldowns").is_object()) {
        for (const auto& [hash, v] : root.at("recheck_cooldowns").items()) {
            if (v.is_number()) state.recheck_cooldowns[hash] = v.get<double>();
        }
    }
    return state;
}

}  // namespace auto_qb::ops