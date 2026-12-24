#include "auto_qb/fuse/module.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cmath>
#include <exception>
#include <limits>
#include <nlohmann/json.hpp>
#include <set>
#include <sstream>
#include <stdexcept>
#include <utility>

namespace auto_qb::fuse {

using Json = nlohmann::ordered_json;

namespace {

std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

double json_number(const Json& object, const char* key, double fallback) {
    if (!object.is_object() || !object.contains(key) || !object.at(key).is_number()) {
        return fallback;
    }
    try {
        return object.at(key).get<double>();
    } catch (...) {
        return fallback;
    }
}

std::int64_t json_i64(const Json& object, const char* key, std::int64_t fallback) {
    if (!object.is_object() || !object.contains(key) || !object.at(key).is_number_integer()) {
        return fallback;
    }
    try {
        return object.at(key).get<std::int64_t>();
    } catch (...) {
        return fallback;
    }
}

std::int64_t json_i64_first(const Json& object,
                           std::initializer_list<const char*> keys,
                           std::int64_t fallback) {
    for (const char* key : keys) {
        if (object.is_object() && object.contains(key) && object.at(key).is_number_integer()) {
            try {
                return object.at(key).get<std::int64_t>();
            } catch (...) {
                // Try the next compatibility key.
            }
        }
    }
    return fallback;
}

bool json_bool(const Json& object, const char* key, bool fallback) {
    if (!object.is_object() || !object.contains(key) || !object.at(key).is_boolean()) {
        return fallback;
    }
    return object.at(key).get<bool>();
}

std::string json_string(const Json& object, const char* key) {
    if (!object.is_object() || !object.contains(key) || !object.at(key).is_string()) return {};
    return object.at(key).get<std::string>();
}

std::vector<std::string> chunk(const std::vector<std::string>& values, std::size_t start) {
    const std::size_t end = std::min(values.size(), start + 100);
    return std::vector<std::string>(values.begin() + static_cast<std::ptrdiff_t>(start),
                                    values.begin() + static_cast<std::ptrdiff_t>(end));
}

constexpr double kOwnWriteTtlSeconds = 10.0;

}  // namespace

std::string normalize_hash(std::string hash) {
    return lower_ascii(std::move(hash));
}

bool is_paused_torrent(const contracts::Torrent& torrent) {
    static const std::set<std::string> kPausedStates = {
        "pausedDL", "pausedUP", "stoppedDL", "stoppedUP"};
    return kPausedStates.contains(torrent.state);
}

bool is_complete_torrent(const contracts::Torrent& torrent) {
    const bool complete_by_progress = torrent.progress >= 1.0;
    const bool complete_by_amount_left = torrent.amount_left == 0;
    if (!complete_by_progress || !complete_by_amount_left) return false;
    static const std::set<std::string> kNonCompleteStates = {
        "checkingDL", "checkingUP", "checkingResumeData", "moving",
        "allocating", "metaDL", "forcedMetaDL"};
    return !kNonCompleteStates.contains(torrent.state);
}

std::string serialize_fuse_state(const FuseState& state) {
    Json root{{"entries", Json::object()}};
    for (const auto& [hash, entry] : state.entries) {
        Json item;
        item["hash"] = entry.hash;
        item["status"] = entry.status;
        if (!entry.reason.empty()) item["reason"] = entry.reason;
        item["fence"] = entry.fence_bytes;
        item["orig_limit"] = entry.original_limit_bytes;
        item["armed_at"] = entry.armed_at;
        item["confirm_count"] = entry.confirm_count;
        item["rearm"] = entry.rearm_count;
        item["was_incomplete"] = entry.was_incomplete;
        item["tagged"] = entry.tagged;
        root["entries"][hash] = std::move(item);
    }
    return root.dump(2);
}

FuseState parse_fuse_state(const std::string& json_text, std::vector<std::string>* errors) {
    FuseState result;
    Json root = Json::object();
    try {
        root = Json::parse(json_text);
    } catch (const std::exception& e) {
        if (errors) errors->push_back(std::string("download_fuse 状态不是合法 JSON: ") + e.what());
        return result;
    }

    Json entries = Json::object();
    if (root.is_object() && root.contains("entries") && root.at("entries").is_object()) {
        entries = root.at("entries");
    } else if (root.is_object()) {
        entries = root;
    } else {
        if (errors) errors->push_back("download_fuse 状态根节点必须是对象");
        return result;
    }

    for (auto it = entries.begin(); it != entries.end(); ++it) {
        if (!it.value().is_object()) {
            if (errors) errors->push_back("download_fuse 条目必须是对象: " + it.key());
            continue;
        }
        const Json& item = it.value();
        FuseEntry entry;
        entry.hash = json_string(item, "hash");
        if (entry.hash.empty()) entry.hash = it.key();
        entry.hash = normalize_hash(entry.hash);
        const std::string status = json_string(item, "status");
        entry.status = status.empty() ? kStatusArmed : status;
        entry.reason = json_string(item, "reason");
        entry.fence_bytes =
            json_i64_first(item, {"fence", "fence_bytes"}, 0);
        entry.original_limit_bytes =
            json_i64_first(item, {"orig_limit", "orig_limit_bytes"}, 0);
        entry.armed_at = json_number(item, "armed_at", 0.0);
        entry.confirm_count = static_cast<int>(json_i64(item, "confirm_count", 0));
        entry.rearm_count = static_cast<int>(
            json_i64_first(item, {"rearm", "rear", "rearm_count"}, 0));
        entry.was_incomplete = json_bool(item, "was_incomplete", false);
        entry.tagged = json_bool(item, "tagged", false);
        result.entries[entry.hash] = std::move(entry);
    }
    return result;
}

FuseConfigApplyResult validate_fuse_config(const DownloadFuseConfigView& config) {
    FuseConfigApplyResult result;
    if (config.download_limit_bytes_per_second <= 0) {
        result.errors.emplace_back("download_fuse.download_limit: 必须 > 0(qB 语义 0 = 不限速)");
    } else if (config.download_limit_bytes_per_second % 1024 != 0) {
        result.errors.emplace_back("download_fuse.download_limit: 须为整数 KiB");
    } else {
        const std::int64_t kib = config.download_limit_bytes_per_second / 1024;
        if (kib % 2 == 0) {
            result.errors.emplace_back("download_fuse.download_limit: KiB 数须为奇数: " +
                                       std::to_string(kib));
        } else if (kib > 1024) {
            result.errors.emplace_back("download_fuse.download_limit: 须 <= 1024KiB: " +
                                       std::to_string(kib));
        }
    }

    if (config.confirm_ticks < 1 || config.confirm_ticks > 20) {
        result.errors.emplace_back("download_fuse.confirm_ticks: 须在 1-20 范围内: " +
                                   std::to_string(config.confirm_ticks));
    }
    if (config.fuse_tag.empty()) {
        result.errors.emplace_back("download_fuse.fuse_tag: 必须是非空字符串");
    } else if (config.fuse_tag.find(',') != std::string::npos) {
        result.errors.emplace_back("download_fuse.fuse_tag: 不得包含逗号(qB 标签分隔符): " +
                                  config.fuse_tag);
    } else {
        const auto first = config.fuse_tag.find_first_not_of(" \t\r\n");
        const auto last = config.fuse_tag.find_last_not_of(" \t\r\n");
        if (first == std::string::npos || first != 0 || last + 1 != config.fuse_tag.size()) {
            result.errors.emplace_back("download_fuse.fuse_tag: 首尾不得含空白(qB 会裁剪): " +
                                       config.fuse_tag);
        }
    }

    result.ok = result.errors.empty();
    return result;
}

FuseModule::FuseModule(std::shared_ptr<const contracts::ConfigView> config,
                       TorrentReadModel& torrents,
                       WriteActionsPort& writes)
    : config_(std::move(config)), torrents_(torrents), writes_(writes) {
    clock_ = []() {
        return std::chrono::duration<double>(
                   std::chrono::system_clock::now().time_since_epoch())
            .count();
    };
}

void FuseModule::configure(std::shared_ptr<const contracts::ConfigView> config) {
    config_ = std::move(config);
}

FuseConfigApplyResult FuseModule::apply_config(
    std::shared_ptr<const contracts::ConfigView> config) {
    FuseConfigApplyResult result;
    if (!config) {
        result.ok = false;
        result.errors.emplace_back("download_fuse hot reload rejected empty configuration");
        return result;
    }

    result = validate_fuse_config(config->download_fuse);
    if (!result.ok) return result;

    configure(std::move(config));
    return result;
}

void FuseModule::set_clock(std::function<double()> clock) {
    if (clock) clock_ = std::move(clock);
}

void FuseModule::set_state_slice(FuseStateSlice& state_slice) {
    state_slice_ = &state_slice;
    state_ = state_slice.get();
    state_loaded_ = true;
    streaks_.clear();
}

void FuseModule::set_dry_run(bool dry_run) { dry_run_ = dry_run; }

void FuseModule::start() {
    running_ = true;
}

void FuseModule::stop() {
    running_ = false;
    reset_transient_state();
}

bool FuseModule::enabled() const {
    return config_ && config_->download_fuse.enabled;
}

const DownloadFuseConfigView& FuseModule::config() const {
    static const DownloadFuseConfigView kDefault;
    return config_ ? config_->download_fuse : kDefault;
}

FuseState FuseModule::state() const {
    return state_;
}

double FuseModule::current_time() const {
    return clock_ ? clock_() : 0.0;
}

void FuseModule::ensure_state_loaded() {
    if (state_loaded_) return;
    if (state_slice_) state_ = state_slice_->get();
    state_loaded_ = true;
}

void FuseModule::reset_transient_state() {
    streaks_.clear();
    tag_warning_logged_ = false;
}

FuseWriteCall FuseModule::record_write(const std::string& action,
                                      const std::vector<std::string>& hashes,
                                      const std::vector<std::string>& tags,
                                      std::int64_t limit_bytes,
                                      bool dry_run,
                                      const WriteReceipt& receipt) {
    FuseWriteCall call;
    call.action = action;
    call.hashes = hashes;
    call.tags = tags;
    call.limit_bytes = limit_bytes;
    call.dry_run = dry_run;
    call.receipt_status = receipt.status;
    call.receipt_detail = receipt.detail;
    return call;
}

bool FuseModule::persist_state(const FuseState& candidate,
                               FuseResult& result,
                               bool immediate) {
    if (candidate == state_) {
        result.state_changed = false;
        result.state_saved = false;
        return true;
    }

    result.state_changed = true;

    // Confirmation/rearm counters are dirty state. The ledger is flushed on its
    // normal interval unless a qB write or structural deletion makes immediate
    // durability necessary.
    if (!immediate) {
        try {
            if (state_slice_) state_slice_->set(candidate);
            state_ = candidate;
            result.state_saved = true;
            return true;
        } catch (const std::exception& e) {
            result.status = "error";
            result.state_saved = false;
            result.error = e.what();
            return false;
        }
    }

    if (!state_slice_) {
        state_ = candidate;
        result.state_saved = true;
        return true;
    }

    std::string error;
    if (!state_slice_->save(candidate, &error)) {
        result.status = "error";
        result.state_saved = false;
        result.error = error.empty() ? "download_fuse 状态保存失败" : error;
        return false;
    }
    state_ = candidate;
    result.state_saved = true;
    return true;
}

void FuseModule::rollback_state(const FuseState& previous,
                                const std::map<std::string, int>& previous_streaks) {
    state_ = previous;
    streaks_ = previous_streaks;
}

void FuseModule::scan_unmanaged(const std::string& hash,
                                const contracts::Torrent& torrent,
                                std::int64_t dl_limit,
                                std::int64_t download_speed,
                                double now,
                                FuseState& state,
                                std::map<std::string, int>& streaks,
                                Planning& plan,
                                FuseResult& counters) {
    const bool complete = is_complete_torrent(torrent);
    const std::int64_t fence = config().download_limit_bytes_per_second;
    const std::string tag = config().fuse_tag;

    if (complete && dl_limit == 0) {
        FuseEntry entry;
        entry.hash = hash;
        entry.status = kStatusArmed;
        entry.fence_bytes = fence;
        entry.original_limit_bytes = 0;
        entry.armed_at = now;
        state.entries[hash] = std::move(entry);
        plan.arm.push_back(hash);
        ++counters.armed;
        return;
    }

    if (complete && dl_limit == fence && dl_limit > 0) {
        const bool paused = is_paused_torrent(torrent);
        FuseEntry entry;
        entry.hash = hash;
        entry.fence_bytes = fence;
        entry.original_limit_bytes = 0;
        entry.armed_at = now;
        if (paused && torrent.tags.contains(tag)) {
            entry.status = kStatusTriggered;
            entry.reason = "adopt: 完成+哨兵限速+暂停+标签";
            entry.tagged = true;
        } else {
            entry.status = kStatusArmed;
        }
        state.entries[hash] = std::move(entry);
        ++counters.adopted;
        return;
    }

    if (complete && download_speed > 0) {
        int& count = streaks[hash];
        ++count;
        if (count >= config().confirm_ticks) {
            FuseEntry entry;
            entry.hash = hash;
            entry.status = kStatusTriggered;
            entry.reason = "连续 " + std::to_string(count) +
                           " 拍 dlspeed>0(已有限速 " + std::to_string(dl_limit) + "B/s)";
            entry.fence_bytes = 0;
            entry.original_limit_bytes = dl_limit;
            entry.armed_at = now;
            entry.confirm_count = count;
            entry.tagged = torrent.tags.contains(tag);
            state.entries[hash] = std::move(entry);
            plan.pause.push_back(hash);
            if (!entry.tagged) plan.add_tags.push_back(hash);
            ++counters.paused;
        }
        return;
    }

    streaks.erase(hash);
}

void FuseModule::advance_armed(const std::string& hash,
                               const contracts::Torrent& torrent,
                               FuseEntry& entry,
                               std::int64_t dl_limit,
                               std::int64_t download_speed,
                               double now,
                               FuseState& state,
                               std::map<std::string, int>& streaks,
                               Planning& plan) {
    (void)state;
    (void)now;
    const std::int64_t fence = entry.fence_bytes;
    if (dl_limit == 0) {
        ++entry.rearm_count;
        if (entry.rearm_count >= 3) {
            entry.status = kStatusReleased;
            entry.confirm_count = 0;
            entry.was_incomplete = false;
            streaks.erase(hash);
            return;
        }
        // The first two zero-limit observations are retried. A successful write
        // is reflected by dl_limit==fence on the next sync; a write failure and
        // an external clear are intentionally indistinguishable.
        plan.arm.push_back(hash);
        return;
    }

    if (fence > 0 && dl_limit != fence) {
        // An external limit change is not overwritten; release immediately and
        // leave CAS restoration to the explicit release path.
        entry.status = kStatusReleased;
        entry.confirm_count = 0;
        entry.was_incomplete = false;
        return;
    }

    entry.rearm_count = 0;
    if (download_speed <= 0) {
        entry.confirm_count = 0;
        streaks.erase(hash);
        return;
    }

    ++entry.confirm_count;
    if (entry.confirm_count >= config().confirm_ticks) {
        entry.status = kStatusTriggered;
        entry.reason = "连续 " + std::to_string(entry.confirm_count) + " 拍 dlspeed>0";
        entry.tagged = torrent.tags.contains(config().fuse_tag);
        plan.pause.push_back(hash);
        if (!entry.tagged) plan.add_tags.push_back(hash);
    }
}

void FuseModule::advance_triggered(const std::string& hash,
                                  const contracts::Torrent& torrent,
                                  FuseEntry& entry,
                                  std::int64_t download_speed,
                                  double now,
                                  Planning& plan) {
    const std::string tag = config().fuse_tag;
    if (entry.tagged && !torrent.tags.contains(tag)) {
        entry.tagged = false;
        if (!tag_warning_logged_) {
            tag_warning_logged_ = true;
        }
    }

    if (is_paused_torrent(torrent)) {
        pause_pending_until_.erase(hash);
        return;
    }

    if (download_speed > 0) {
        const auto pending = pause_pending_until_.find(hash);
        if (pending == pause_pending_until_.end() || now >= pending->second) {
            plan.pause.push_back(hash);
        }
    }
}

void FuseModule::advance_released(const std::string& hash,
                                 const contracts::Torrent& torrent,
                                 FuseEntry& entry,
                                 std::int64_t download_speed,
                                 std::int64_t dl_limit,
                                 double now,
                                 FuseState& state,
                                 Planning& plan) {
    (void)state;
    const bool complete = is_complete_torrent(torrent);
    if (!complete) {
        entry.was_incomplete = true;
        return;
    }

    if (complete && download_speed == 0 && dl_limit == 0 && entry.was_incomplete) {
        entry.was_incomplete = false;
        entry.status = kStatusArmed;
        entry.confirm_count = 0;
        entry.rearm_count = 0;
        entry.fence_bytes = config().download_limit_bytes_per_second;
        entry.original_limit_bytes = dl_limit;
        entry.armed_at = now;
        entry.reason.clear();
        plan.arm.push_back(hash);
    }
}

FuseResult FuseModule::execute_scan(FuseState& candidate, Planning plan, double now,
                                   bool dry_run) {
    FuseResult result;
    result.dry_run = dry_run;
    result.status = dry_run ? "dry_run" : "ok";
    result.scanned = 0;
    result.armed = static_cast<int>(plan.arm.size());
    result.paused = static_cast<int>(plan.pause.size());
    result.tagged = static_cast<int>(plan.add_tags.size());

    const std::int64_t fence = config().download_limit_bytes_per_second;
    const std::string tag = config().fuse_tag;

    auto run_chunked = [&](const std::vector<std::string>& hashes,
                           const std::string& action,
                           const std::vector<std::string>& tags,
                           std::int64_t limit) -> bool {
        for (std::size_t start = 0; start < hashes.size(); start += 100) {
            auto batch = chunk(hashes, start);
            WriteReceipt receipt;
            try {
                if (action == "set_download_limit") {
                    receipt = writes_.set_download_limit(batch, static_cast<int>(limit), dry_run);
                } else if (action == "pause") {
                    receipt = writes_.pause_torrents(batch, dry_run);
                } else if (action == "add_tags") {
                    receipt = writes_.add_tags(batch, tags, dry_run);
                } else if (action == "remove_tags") {
                    receipt = writes_.remove_tags(batch, tags, dry_run);
                } else {
                    receipt.status = "error";
                    receipt.detail = "unknown fuse write action: " + action;
                }
            } catch (const std::exception& e) {
                receipt.status = "error";
                receipt.detail = e.what();
            }
            result.writes.push_back(record_write(action, batch, tags, limit, dry_run, receipt));
            if (!receipt.ok()) {
                result.status = "error";
                result.error = receipt.detail.empty() ? ("fuse write failed: " + action)
                                                       : receipt.detail;
                ++result.failed;
                return false;
            }
            if (action == "add_tags" && !dry_run) {
                for (const auto& h : batch) {
                    auto it = candidate.entries.find(h);
                    if (it != candidate.entries.end()) it->second.tagged = true;
                }
            }
            if (action == "pause" && !dry_run) {
                for (const auto& h : batch) {
                    pause_pending_until_[h] = now + kOwnWriteTtlSeconds;
                }
            }
        }
        return true;
    };

    if (!plan.arm.empty() && !run_chunked(plan.arm, "set_download_limit", {}, fence)) {
        return result;
    }
    if (!plan.pause.empty() && !run_chunked(plan.pause, "pause", {}, 0)) {
        return result;
    }
    if (!plan.add_tags.empty() &&
        !run_chunked(plan.add_tags, "add_tags", std::vector<std::string>{tag}, 0)) {
        return result;
    }

    const bool structural_change =
        candidate.entries.size() != state_.entries.size();
    const bool immediate_persist = !result.writes.empty() || structural_change;
    if (!persist_state(candidate, result, immediate_persist)) {
        return result;
    }
    return result;
}

FuseResult FuseModule::run(double now, bool dry_run_override) {
    const bool dry_run = dry_run_override || dry_run_;
    if (dry_run) {
        FuseResult result;
        result.status = "dry_run";
        result.dry_run = true;
        return result;
    }
    if (!running_) {
        FuseResult result;
        result.status = "stopped";
        return result;
    }
    if (!enabled()) {
        FuseResult result;
        result.status = "disabled";
        return result;
    }

    ensure_state_loaded();
    if (!torrents_.snapshot()) {
        FuseResult result;
        result.status = "unavailable";
        result.error = "torrent snapshot is unavailable";
        return result;
    }

    const double effective_now = now > 0.0 ? now : current_time();
    const FuseState previous_state = state_;
    const auto previous_streaks = streaks_;
    FuseState candidate = state_;
    std::map<std::string, int> streaks = streaks_;
    Planning plan;
    FuseResult counters;
    counters.scanned = static_cast<int>(torrents_.snapshot()->size());

    const auto snapshot = torrents_.snapshot();
    for (const auto& [raw_hash, torrent] : *snapshot) {
        const std::string hash = normalize_hash(raw_hash);
        const std::int64_t dl_limit = std::max<std::int64_t>(0, torrent.dl_limit);
        const std::int64_t download_speed = std::max<std::int64_t>(0, torrent.download_speed);

        auto it = candidate.entries.find(hash);
        if (it != candidate.entries.end() &&
            it->second.status != kStatusArmed &&
            it->second.status != kStatusTriggered &&
            it->second.status != kStatusReleased) {
            candidate.entries.erase(it);
            streaks.erase(hash);
            it = candidate.entries.end();
        }

        if (it == candidate.entries.end()) {
            scan_unmanaged(hash, torrent, dl_limit, download_speed, effective_now,
                           candidate, streaks, plan, counters);
            continue;
        }

        FuseEntry& entry = it->second;
        if (entry.status == kStatusArmed) {
            advance_armed(hash, torrent, entry, dl_limit, download_speed, effective_now,
                          candidate, streaks, plan);
        } else if (entry.status == kStatusTriggered) {
            advance_triggered(hash, torrent, entry, download_speed, effective_now, plan);
        } else if (entry.status == kStatusReleased) {
            advance_released(hash, torrent, entry, download_speed, dl_limit, effective_now,
                             candidate, plan);
        }
    }

    for (auto it = candidate.entries.begin(); it != candidate.entries.end();) {
        if (!snapshot->contains(it->first)) {
            streaks.erase(it->first);
            it = candidate.entries.erase(it);
        } else {
            ++it;
        }
    }

    FuseResult result = execute_scan(candidate, plan, effective_now, false);
    result.scanned = counters.scanned;
    if (result.status == "error") {
        rollback_state(previous_state, previous_streaks);
        return result;
    }

    state_ = std::move(candidate);
    streaks_ = std::move(streaks);
    last_result_ = result;
    return result;
}

FuseResult FuseModule::execute_release(FuseState& candidate, Planning plan, bool dry_run) {
    FuseResult result;
    result.dry_run = dry_run;
    result.status = dry_run ? "dry_run" : "ok";
    result.released = static_cast<int>(candidate.entries.size());
    result.restored = 0;

    const std::string tag = config().fuse_tag;
    for (const auto& [limit, hashes] : plan.restore_limits) {
        if (hashes.empty()) continue;
        for (std::size_t start = 0; start < hashes.size(); start += 100) {
            auto batch = chunk(hashes, start);
            WriteReceipt receipt;
            try {
                receipt = writes_.set_download_limit(batch, static_cast<int>(limit), dry_run);
            } catch (const std::exception& e) {
                receipt.status = "error";
                receipt.detail = e.what();
            }
            result.writes.push_back(
                record_write("set_download_limit", batch, {}, limit, dry_run, receipt));
            if (!receipt.ok()) {
                result.status = "error";
                result.error = receipt.detail.empty() ? "fuse release limit write failed"
                                                      : receipt.detail;
                ++result.failed;
                return result;
            }
            result.restored += static_cast<int>(batch.size());
        }
    }

    if (!plan.remove_tags.empty()) {
        for (std::size_t start = 0; start < plan.remove_tags.size(); start += 100) {
            auto batch = chunk(plan.remove_tags, start);
            WriteReceipt receipt;
            try {
                receipt = writes_.remove_tags(batch, std::vector<std::string>{tag}, dry_run);
            } catch (const std::exception& e) {
                receipt.status = "error";
                receipt.detail = e.what();
            }
            result.writes.push_back(record_write("remove_tags", batch, {tag}, 0, dry_run, receipt));
            if (!receipt.ok()) {
                result.status = "error";
                result.error = receipt.detail.empty() ? "fuse release tag write failed"
                                                      : receipt.detail;
                ++result.failed;
                return result;
            }
            if (!dry_run) {
                for (const auto& h : batch) {
                    auto it = candidate.entries.find(h);
                    if (it != candidate.entries.end()) it->second.tagged = false;
                }
            }
        }
    }

    if (!dry_run && !persist_state(candidate, result, true)) return result;
    if (dry_run) {
        result.state_changed = false;
        result.state_saved = false;
    }
    return result;
}

FuseResult FuseModule::release(const std::vector<std::string>& hashes,
                               bool dry_run,
                               double now) {
    (void)now;
    ensure_state_loaded();

    FuseResult result;
    if (hashes.empty() && state_.entries.empty()) {
        result.status = "idle";
        return result;
    }

    std::set<std::string> wanted;
    for (const auto& hash : hashes) {
        const std::string normalized = normalize_hash(hash);
        if (!normalized.empty()) wanted.insert(normalized);
    }

    FuseState candidate = state_;
    Planning plan;
    const std::string tag = config().fuse_tag;
    const auto snapshot = torrents_.snapshot();
    int released_count = 0;

    for (auto& [hash, entry] : candidate.entries) {
        if (entry.status == kStatusReleased) continue;
        if (!wanted.empty() && !wanted.contains(hash)) continue;
        ++released_count;

        const contracts::Torrent* current = nullptr;
        if (snapshot) {
            auto torrent_it = snapshot->find(hash);
            if (torrent_it != snapshot->end()) current = &torrent_it->second;
        }

        const std::int64_t fence = std::max<std::int64_t>(0, entry.fence_bytes);
        const std::int64_t original = std::max<std::int64_t>(0, entry.original_limit_bytes);
        if (fence > 0 && current) {
            const std::int64_t current_limit =
                std::max<std::int64_t>(0, current->dl_limit);
            if (current_limit == fence && original != current_limit) {
                plan.restore_limits[original].push_back(hash);
            }
        }

        if (entry.status == kStatusTriggered && current && current->tags.contains(tag)) {
            plan.remove_tags.push_back(hash);
        }

        entry.status = kStatusReleased;
        entry.confirm_count = 0;
        entry.was_incomplete = false;
    }

    if (released_count == 0) {
        FuseResult idle;
        idle.status = "idle";
        idle.released = 0;
        return idle;
    }

    if (dry_run) {
        FuseResult dry_result;
        dry_result.status = "dry_run";
        dry_result.dry_run = true;
        dry_result.state_changed = false;
        dry_result.state_saved = false;
        dry_result.released = released_count;
        return dry_result;
    }

    const FuseState previous = state_;
    const auto previous_streaks = streaks_;
    FuseResult release_result = execute_release(candidate, plan, false);
    if (release_result.status == "error") {
        rollback_state(previous, previous_streaks);
        return release_result;
    }

    state_ = std::move(candidate);
    release_result.released = released_count;
    release_result.status = "ok";
    last_result_ = release_result;
    return release_result;
}

void FuseModule::on_post(const contracts::Post& event) {
    (void)event;
    run(0.0, dry_run_);
}

}  // namespace auto_qb::fuse
