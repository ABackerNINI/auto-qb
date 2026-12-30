#include "auto_qb/transfer/module.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cmath>
#include <exception>
#include <sstream>
#include <nlohmann/json.hpp>
#include <utility>

#include "auto_qb/platform/logging.hpp"

namespace auto_qb::transfer {

using Json = nlohmann::ordered_json;

namespace {

constexpr double kProgressTolerance = 1e-9;

const std::set<std::string>& missing_states() {
    static const std::set<std::string> states = {"missingFiles"};
    return states;
}

const std::set<std::string>& download_pipeline_states() {
    static const std::set<std::string> states = {
        "metaDL", "downloading", "stalledDL", "queuedDL", "checkingDL", "allocating", "forcedDL"};
    return states;
}

const std::set<std::string>& allowed_states() {
    static const std::set<std::string> states = {
        "uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "forcedUP", "checkingUP",
        "pausedDL", "stoppedDL", "error"};
    return states;
}

std::string json_string(const Json& value, const char* key, const std::string& fallback = "") {
    if (value.contains(key) && value.at(key).is_string()) return value.at(key).get<std::string>();
    return fallback;
}

std::string json_string_fallback(const Json& value,
                                 const std::vector<const char*>& keys,
                                 const std::string& fallback = "") {
    for (const char* key : keys) {
        if (value.contains(key) && value.at(key).is_string()) {
            return value.at(key).get<std::string>();
        }
    }
    return fallback;
}

bool json_bool(const Json& value, const char* key, bool fallback = false) {
    if (!value.contains(key)) return fallback;
    const auto& item = value.at(key);
    if (item.is_boolean()) return item.get<bool>();
    if (item.is_number_integer()) return item.get<std::int64_t>() != 0;
    if (item.is_string()) {
        const std::string text = item.get<std::string>();
        return text == "true" || text == "True" || text == "1";
    }
    return fallback;
}

double json_number(const Json& value, const char* key, double fallback = 0.0) {
    if (!value.contains(key) || !value.at(key).is_number()) return fallback;
    return value.at(key).get<double>();
}

std::int64_t json_i64(const Json& value, const char* key, std::int64_t fallback = 0) {
    if (!value.contains(key) || !value.at(key).is_number()) return fallback;
    return value.at(key).get<std::int64_t>();
}

std::string trim(std::string value) {
    auto is_space = [](unsigned char c) {
        return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\v' || c == '\f';
    };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) {
        value.erase(value.begin());
    }
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) {
        value.pop_back();
    }
    return value;
}

std::string normalize_path_separators(std::string path) {
    std::replace(path.begin(), path.end(), '\\', '/');
    return path;
}

std::string number_text(double value) {
    if (std::isfinite(value) && value == std::floor(value)) {
        return std::to_string(static_cast<std::int64_t>(value));
    }
    std::ostringstream out;
    out << value;
    return out.str();
}

std::string join_tags(const std::set<std::string>& tags) {
    std::vector<std::string> cleaned;
    cleaned.reserve(tags.size());
    for (const auto& tag : tags) {
        const std::string item = trim(tag);
        if (!item.empty()) cleaned.push_back(item);
    }
    std::string result;
    for (std::size_t i = 0; i < cleaned.size(); ++i) {
        if (i) result += ",";
        result += cleaned[i];
    }
    return result;
}

std::string source_hash_of(const Torrent& torrent) {
    if (!torrent.hash_v1.empty()) return torrent.hash_v1;
    return torrent.id;
}

}  // namespace

TransferGate gate_verdict(const std::string& state) {
    const std::string normalized = state;
    if (missing_states().count(normalized)) {
        return {true, kCodeMissingFiles,
                "源数据文件已丢失(missingFiles), 不可转移"};
    }
    if (download_pipeline_states().count(normalized)) {
        return {true, kCodeBlockedState, "下载管线态(" + normalized + "), 不可转移"};
    }
    if (!allowed_states().count(normalized)) {
        return {true, kCodeBlockedState,
                "未知状态(" + (normalized.empty() ? "空" : normalized) + "), 保守拦截"};
    }
    return {};
}

std::string normalize_hash(std::string hash) {
    return trim(std::move(hash));
}

std::string map_save_path(const std::string& save_path,
                           const std::vector<TransferPathMapView>& rules) {
    const std::string normalized = normalize_path_separators(save_path);
    // Deliberate raw prefix semantics shared with Python map_save_path: a sibling
    // root such as C:\data2 also starts with C:\data. A path-segment boundary
    // would be a cross-stack semantic change, not a local C++ bugfix.
    for (const auto& rule : rules) {
        const std::string from = rule.from;
        if (from.empty()) continue;
        const std::string normalized_from = normalize_path_separators(from);
        if (normalized.size() >= normalized_from.size() &&
            normalized.compare(0, normalized_from.size(), normalized_from) == 0) {
            // The replacement is applied to the original path so Windows separators
            // in the destination suffix are preserved.
            return rule.to + save_path.substr(from.size());
        }
    }
    return save_path;
}

std::pair<bool, std::string> decide_skip_check(double progress, bool skip_check_enabled) {
    if (!skip_check_enabled) return {false, ""};
    if (progress >= 1.0 - kProgressTolerance) return {true, ""};
    return {false, "未完成, 已自动改为校验添加"};
}

std::string serialize_transfer_state(const TransferState& state) {
    Json root;
    root["version"] = 1;
    root["updated_at"] = state.updated_at;
    Json records = Json::object();
    for (const auto& [hash, record] : state.results) {
        Json item;
        item["hash"] = record.hash;
        item["source_hash"] = record.source_hash;
        item["target"] = record.target_name;
        item["status"] = record.status;
        item["code"] = record.code;
        item["reason"] = record.reason;
        item["phase"] = record.phase;
        item["keep_source"] = record.keep_source;
        item["source_deleted"] = record.source_deleted;
        item["delete_source_files"] = record.delete_source_files;
        item["skip_check"] = record.skip_check;
        item["verified"] = record.verified;
        item["target_paused"] = record.target_paused;
        item["dry_run"] = record.dry_run;
        item["attempts"] = record.attempts;
        item["updated_at"] = record.updated_at;
        records[hash] = std::move(item);
    }
    root["results"] = std::move(records);
    return root.dump();
}

TransferState parse_transfer_state(const std::string& json_text,
                                  std::vector<std::string>* errors) {
    TransferState state;
    Json root;
    try {
        root = Json::parse(json_text);
    } catch (const std::exception& e) {
        if (errors) errors->push_back(std::string("transfer state invalid JSON: ") + e.what());
        return state;
    }
    if (!root.is_object()) {
        if (errors) errors->push_back("transfer state must be an object");
        return state;
    }
    state.updated_at = json_number(root, "updated_at", 0.0);
    const Json* records = nullptr;
    if (root.contains("results") && root.at("results").is_object()) {
        records = &root.at("results");
    } else if (root.contains("entries") && root.at("entries").is_object()) {
        // Tolerate a state-slice shape used by the other modules.
        records = &root.at("entries");
    } else if (root.contains("records") && root.at("records").is_object()) {
        records = &root.at("records");
    }
    if (!records) return state;

    for (auto it = records->begin(); it != records->end(); ++it) {
        if (!it.value().is_object()) continue;
        const auto& value = it.value();
        TransferRecord record;
        record.hash = json_string_fallback(value, {"hash"}, it.key());
        record.source_hash = json_string_fallback(value, {"source_hash", "infohash", "来源哈希"});
        record.target_name = json_string_fallback(value, {"target", "target_name", "目标"});
        record.status = json_string_fallback(value, {"status", "状态"}, "failed");
        record.code = json_string(value, "code");
        record.reason = json_string_fallback(value, {"reason", "原因"});
        record.phase = json_string(value, "phase");
        record.keep_source = json_bool(value, "keep_source", false);
        record.source_deleted = json_bool(value, "source_deleted", false);
        // Source data deletion is a hard safety invariant. Legacy persisted
        // delete_files=true is metadata-only in the current implementation and
        // must never be projected back as a data-file deletion permission.
        record.delete_source_files = false;
        record.skip_check = json_bool(value, "skip_check", false);
        record.verified = json_bool(value, "verified", false);
        record.target_paused = json_bool(value, "target_paused", false);
        record.dry_run = json_bool(value, "dry_run", false);
        record.attempts = static_cast<int>(json_i64(value, "attempts", 1));
        record.updated_at = json_number(value, "updated_at", 0.0);
        if (record.hash.empty()) record.hash = it.key();
        state.results[it.key()] = std::move(record);
    }
    return state;
}

TransferModule::TransferModule()
    : config_(std::make_shared<contracts::ConfigView>()) {}

TransferModule::TransferModule(std::shared_ptr<const contracts::ConfigView> config,
                               TorrentReadModel& torrents,
                               QbReadPort& source_qb,
                               WriteActionsPort& writes,
                               TransferTargetFactory target_factory)
    : config_(std::move(config)),
      torrents_(&torrents),
      source_qb_(&source_qb),
      writes_(&writes),
      target_factory_(std::move(target_factory)) {
    if (!config_) config_ = std::make_shared<contracts::ConfigView>();
}

void TransferModule::configure(std::shared_ptr<const contracts::ConfigView> config) {
    auto applied = apply_config(std::move(config));
    (void)applied;
}

TransferConfigApplyResult TransferModule::apply_config(
    std::shared_ptr<const contracts::ConfigView> config) {
    std::lock_guard<std::recursive_mutex> lock(state_mutex_);
    TransferConfigApplyResult result;
    if (!config) {
        result.ok = false;
        result.errors.push_back("transfer config is null");
        return result;
    }

    const auto& transfer = config->web.transfer;
    std::set<std::string> names;
    for (std::size_t i = 0; i < transfer.targets.size(); ++i) {
        const auto& target = transfer.targets[i];
        const std::string where = "web.transfer.targets[" + std::to_string(i) + "]";
        const std::string name = trim(target.name);
        if (name.empty()) {
            result.errors.push_back(where + ".name: 不能为空");
        } else if (!names.insert(name).second) {
            result.errors.push_back(where + ".name: 重名: " + name);
        }
        if (target.type != "qb" && target.type != "tr") {
            result.errors.push_back(where + ".type: 仅支持 qb/tr");
        }
        if (target.enabled && trim(target.base_url).empty()) {
            result.errors.push_back(where + ".base_url: 启用目标时必须配置");
        }
        if (!target.after_state.empty() && target.after_state != "keep" &&
            target.after_state != "paused") {
            result.errors.push_back(where + ".after_state: 仅支持 keep/paused");
        }
        const auto defaults = contracts::default_transfer_fields();
        for (const auto& key : contracts::transfer_field_keys()) {
            const auto found = target.fields.find(key);
            if (found == target.fields.end()) continue;
            if (key == "save_path" && !found->second) {
                result.errors.push_back(where + ".fields.save_path: 保存路径锁死必开");
            }
        }
        for (const auto& mapping : target.path_map) {
            if (trim(mapping.from).empty() || trim(mapping.to).empty()) {
                result.errors.push_back(where + ".path_map: from/to 均不能为空");
            }
        }
        (void)defaults;
    }

    if (!result.errors.empty()) {
        result.ok = false;
        return result;
    }
    config_ = std::move(config);
    return result;
}

const TransferConfigView& TransferModule::config() const {
    static const TransferConfigView empty;
    return config_ ? config_->web.transfer : empty;
}

void TransferModule::set_state_slice(TransferStateSlice& slice) {
    std::lock_guard<std::recursive_mutex> lock(state_mutex_);
    state_slice_ = &slice;
    state_loaded_ = false;
}

void TransferModule::set_clock(std::function<double()> clock) { clock_ = std::move(clock); }
void TransferModule::set_sleeper(std::function<void(double)> sleeper) {
    sleeper_ = std::move(sleeper);
}
void TransferModule::set_verify_timing(double timeout_seconds, double poll_interval_seconds) {
    verify_timeout_ = timeout_seconds > 0 ? timeout_seconds : 10.0;
    poll_interval_ = poll_interval_seconds > 0 ? poll_interval_seconds : 0.5;
}
void TransferModule::set_dry_run(bool dry_run) { dry_run_ = dry_run; }

double TransferModule::current_time() const {
    if (clock_) return clock_();
    return std::chrono::duration<double>(
               std::chrono::system_clock::now().time_since_epoch())
        .count();
}

void TransferModule::ensure_state_loaded() const {
    if (state_loaded_ || !state_slice_) {
        state_loaded_ = true;
        return;
    }
    state_ = state_slice_->get();
    state_loaded_ = true;
}

std::optional<TransferTargetView> TransferModule::resolve_target(
    const std::string& name, bool require_enabled, std::string* error) const {
    std::lock_guard<std::recursive_mutex> lock(state_mutex_);
    const std::string wanted = trim(name);
    for (const auto& target : config().targets) {
        if (trim(target.name) != wanted) continue;
        if (require_enabled && !target.enabled) {
            if (error) *error = "转移目标未启用: " + wanted;
            return std::nullopt;
        }
        return target;
    }
    if (error) *error = "转移目标不存在: " + wanted;
    return std::nullopt;
}

std::pair<bool, std::string> TransferModule::probe_target(const std::string& name) {
    std::string target_error;
    auto target = resolve_target(name, false, &target_error);
    if (!target) return {false, target_error};

    TransferResult adapter_result;
    auto adapter = create_adapter(*target, adapter_result);
    if (!adapter) {
        // Keep the raw adapter reason out of the HTTP body; record it on the
        // error/log trail only and return a normalized, non-leaky reason.
        platform::log_error(std::string("transfer probe adapter create failed: ") +
                            adapter_result.reason);
        return {false, "目标下载器适配器创建失败，请检查目标配置或连接"};
    }
    try {
        const std::string info = adapter->test_connection();
        return {true, info};
    } catch (const TransferAdapterError& e) {
        platform::log_error(std::string("transfer probe adapter error: ") + e.what());
        return {false, "目标连接失败，请检查目标地址与凭证"};
    } catch (const std::exception& e) {
        platform::log_error(std::string("transfer probe exception: ") + e.what());
        return {false, "目标连接失败，请检查目标地址与凭证"};
    }
}

std::vector<TransferCandidate> TransferModule::discover_candidates(
    const std::vector<std::string>& requested_hashes) const {
    std::vector<TransferCandidate> out;
    if (!torrents_) return out;

    std::vector<std::string> ids;
    if (requested_hashes.empty()) {
        const auto snapshot = torrents_->snapshot();
        ids.reserve(snapshot->size());
        for (const auto& torrent : *snapshot) ids.push_back(torrent.id);
        std::sort(ids.begin(), ids.end());
    } else {
        std::set<std::string> unique;
        for (const auto& raw : requested_hashes) {
            const std::string hash = normalize_hash(raw);
            if (!hash.empty()) unique.insert(hash);
        }
        ids.assign(unique.begin(), unique.end());
    }

    const auto snapshot = torrents_->snapshot();
    for (const auto& requested : ids) {
        TransferCandidate candidate;
        candidate.requested_hash = requested;
        auto torrent_opt = torrents_->find(requested);
        if (!torrent_opt) {
            candidate.found = false;
            candidate.code = kCodeSourceReadFailed;
            candidate.reason = "源种子不存在或尚未同步: " + requested;
            out.push_back(std::move(candidate));
            continue;
        }
        const Torrent& torrent = *torrent_opt;
        candidate.found = true;
        candidate.source_hash = source_hash_of(torrent);
        candidate.state = torrent.state;
        candidate.progress = torrent.progress;
        const auto gate = gate_verdict(torrent.state);
        candidate.eligible = !gate.blocked;
        candidate.code = gate.code;
        candidate.reason = gate.reason;
        out.push_back(std::move(candidate));
    }
    return out;
}

std::map<std::string, std::string> TransferModule::build_fields(
    const Torrent& torrent,
    const TransferTargetView& target,
    const std::string& mapped_save_path,
    bool skip_check) {
    std::map<std::string, std::string> fields;
    auto enabled = [&](const char* key) {
        const auto it = target.fields.find(key);
        return it == target.fields.end() ? false : it->second;
    };
    auto put_text = [&](const char* key, const std::string& value) {
        if (enabled(key) && !value.empty()) fields[key] = value;
    };
    auto put_number = [&](const char* key, double value) {
        if (enabled(key)) fields[key] = number_text(value);
    };

    // save_path is a hard invariant: configuration cannot disable it, and an
    // empty mapped path is rejected by the caller before the add request.
    fields["save_path"] = mapped_save_path;
    put_text("category", torrent.category);
    put_text("tags", join_tags(torrent.tags));
    put_number("share_ratio_limit", torrent.ratio_limit);
    if (enabled("seeding_time_limit")) {
        fields["seeding_time_limit"] = std::to_string(torrent.seeding_time_limit);
    }
    if (enabled("up_limit")) fields["up_limit"] = std::to_string(torrent.up_limit);
    if (enabled("down_limit")) fields["down_limit"] = std::to_string(torrent.dl_limit);
    if (enabled("super_seeding") && torrent.super_seeding) {
        fields["super_seeding"] = "true";
    }
    // skip_check is passed separately to the target add call; qB's form key is
    // is_skip_checking and QbClient owns that wire encoding.
    (void)skip_check;
    return fields;
}

TransferResult TransferModule::make_terminal(const TransferRecord& record,
                                             const std::string& status,
                                             const std::string& code,
                                             const std::string& reason,
                                             const std::string& phase,
                                             const TransferResult* base) const {
    TransferResult result = base ? *base : TransferResult{};
    result.hash = record.hash;
    result.source_hash = record.source_hash;
    result.target_name = record.target_name;
    result.status = status;
    result.code = code;
    result.reason = reason;
    result.phase = phase;
    result.ok = status == kStatusSuccess;
    result.dry_run = record.dry_run;
    result.keep_source = record.keep_source;
    result.source_deleted = record.source_deleted;
    result.delete_source_files = record.delete_source_files;
    result.skip_check = record.skip_check;
    result.verified = record.verified;
    result.target_paused = record.target_paused;
    result.attempts = record.attempts;
    return result;
}

void TransferModule::add_write_call(TransferResult& result,
                                    const std::string& action,
                                    const std::vector<std::string>& hashes,
                                    bool delete_files,
                                    bool dry_run,
                                    const WriteReceipt& receipt) {
    TransferWriteCall call;
    call.action = action;
    call.hashes = hashes;
    call.delete_files = delete_files;
    call.dry_run = dry_run;
    call.receipt_status = receipt.status;
    call.receipt_detail = receipt.detail;
    result.writes.push_back(std::move(call));
}

void TransferModule::persist_record(const TransferRecord& record,
                                    TransferResult& result,
                                    TransferBatchResult& batch) {
    result.state_saved = true;
    if (!state_slice_) {
        state_.results[record.hash] = record;
        state_.updated_at = record.updated_at;
        return;
    }

    const bool had_previous = state_.results.count(record.hash) != 0;
    TransferRecord previous;
    if (had_previous) previous = state_.results.at(record.hash);

    state_.results[record.hash] = record;
    state_.updated_at = record.updated_at;
    state_slice_->set(state_);

    std::string error;
    bool saved = false;
    try {
        saved = state_slice_->save(state_, &error);
    } catch (const std::exception& e) {
        saved = false;
        error = e.what();
    }

    if (!saved) {
        result.state_saved = false;
        batch.state_saved = false;
        if (!batch.error.empty()) batch.error += "; ";
        batch.error += "转移状态保存失败(" + record.hash + "): " + error;
        if (had_previous) {
            state_.results[record.hash] = previous;
        } else {
            state_.results.erase(record.hash);
        }
        state_slice_->set(state_);
    }
}

TransferResult TransferModule::handle_source_failure(
    TransferResult result,
    const std::string& code,
    const std::string& reason,
    const std::string& phase,
    TransferRecord& record) {
    record.status = kStatusFailed;
    record.code = code;
    record.reason = reason;
    record.phase = phase;
    result = make_terminal(record, record.status, code, reason, phase, &result);
    return result;
}

std::shared_ptr<TransferDownloaderPort> TransferModule::create_adapter(
    const TransferTargetView& target, TransferResult& result) {
    if (!target_factory_) {
        result.code = kCodeUnexpected;
        result.reason = "目标下载器适配器工厂未配置";
        result.phase = "adapter";
        return nullptr;
    }
    try {
        auto adapter = target_factory_(target);
        if (!adapter) {
            result.code = kCodeUnexpected;
            result.reason = "目标下载器适配器创建失败";
            result.phase = "adapter";
        }
        return adapter;
    } catch (const std::exception& e) {
        result.code = kCodeUnexpected;
        result.reason = std::string("目标下载器适配器创建异常: ") + e.what();
        result.phase = "adapter";
        return nullptr;
    }
}

bool TransferModule::verify_target(TransferDownloaderPort& adapter,
                                   const std::string& source_hash,
                                   TransferResult& result,
                                   std::string& failure_code,
                                   std::string& failure_reason) {
    if (!adapter.supports_verify()) {
        failure_code = kCodeVerifyUnsupported;
        failure_reason = "目标适配器不支持 hash 验证, 保守保留源种子";
        result.phase = "verify";
        return false;
    }

    const double deadline = current_time() + verify_timeout_;
    double slept = 0.0;
    while (true) {
        std::optional<TransferTargetTorrent> target_torrent;
        try {
            target_torrent = adapter.find_torrent(source_hash);
        } catch (const std::exception& e) {
            failure_code = kCodeTargetError;
            failure_reason = std::string("目标查询异常: ") + e.what();
            result.phase = "verify";
            return false;
        }

        if (target_torrent) {
            const std::string& target_state = target_torrent->state;
            if (target_state == "error" || target_state == "missingFiles") {
                failure_code = kCodeTargetError;
                failure_reason = "目标种子状态异常(" + target_state + ")";
                result.phase = "target_error";
                return false;
            }
            result.verified = true;
            result.phase = "verified";
            return true;
        }

        const double remaining = deadline - current_time();
        if (remaining <= 0.0) {
            failure_code = kCodeVerifyTimeout;
            failure_reason = "目标验证超时, 保守保留源种子";
            result.phase = "verify_timeout";
            return false;
        }
        const double step = std::min(poll_interval_, remaining);
        if (sleeper_) sleeper_(step);
        slept += step;
        if (slept >= verify_timeout_) {
            failure_code = kCodeVerifyTimeout;
            failure_reason = "目标验证超时, 保守保留源种子";
            result.phase = "verify_timeout";
            return false;
        }
    }
}

TransferResult TransferModule::process_one(const TransferTargetView& target,
                                           const std::string& requested_hash,
                                           bool keep_source,
                                           bool dry_run,
                                           double now,
                                           TransferBatchResult& batch) {
    const double timestamp = now > 0 ? now : current_time();
    ensure_state_loaded();

    TransferRecord record;
    record.hash = requested_hash;
    record.target_name = target.name;
    record.attempts = 1;
    record.updated_at = timestamp;
    record.keep_source = keep_source;
    record.delete_source_files = false;  // Never delete source data files.
    if (auto old = state_.results.find(requested_hash); old != state_.results.end()) {
        record.attempts = old->second.attempts + 1;
        record.source_hash = old->second.source_hash;
        record.keep_source = keep_source;
        record.delete_source_files = false;
    }

    TransferResult result;
    result.hash = requested_hash;
    result.target_name = target.name;
    result.attempts = record.attempts;
    result.keep_source = keep_source;
    result.delete_source_files = false;
    result.dry_run = dry_run;
    record.dry_run = dry_run;

    contracts::TorrentRef torrent_ref;
    if (torrents_) torrent_ref = torrents_->find(requested_hash);
    const Torrent* torrent = torrent_ref ? torrent_ref.get() : nullptr;
    if (!torrent) {
        result = handle_source_failure(std::move(result), kCodeSourceReadFailed,
                                       "源种子不存在或尚未同步: " + requested_hash,
                                       "source_read", record);
        persist_record(record, result, batch);
        return result;
    }

    record.source_hash = source_hash_of(*torrent);
    result.source_hash = record.source_hash;

    const auto gate = gate_verdict(torrent->state);
    if (gate.blocked) {
        record.status = kStatusSkipped;
        record.code = gate.code;
        record.reason = gate.reason;
        record.phase = "gate";
        result = make_terminal(record, kStatusSkipped, gate.code, gate.reason, "gate", &result);
        persist_record(record, result, batch);
        return result;
    }

    const auto [skip_check, skip_note] = decide_skip_check(torrent->progress, target.skip_check);
    record.skip_check = skip_check;
    result.skip_check = skip_check;
    if (!skip_note.empty()) result.notes.push_back(skip_note);

    std::vector<std::uint8_t> torrent_bytes;
    if (source_qb_) {
        try {
            torrent_bytes = source_qb_->export_torrent(record.source_hash);
        } catch (const std::exception& e) {
            const std::string reason = std::string("导出 .torrent 失败: ") + e.what();
            const auto* http_error =
                dynamic_cast<const contracts::HttpStatusError*>(&e);
            if (http_error) result.http_status = http_error->http_status();
            const bool auth =
                (http_error && (http_error->http_status() == 401 ||
                                http_error->http_status() == 403)) ||
                reason.find("401") != std::string::npos ||
                reason.find("403") != std::string::npos;
            result = handle_source_failure(
                std::move(result), auth ? kCodeAuthFailed : kCodeExportFailed,
                reason, "export", record);
            persist_record(record, result, batch);
            return result;
        }
    } else {
        result = handle_source_failure(std::move(result), kCodeExportFailed,
                                       "源 qB 读取/导出端口未配置", "export", record);
        persist_record(record, result, batch);
        return result;
    }

    if (torrent_bytes.empty()) {
        result = handle_source_failure(std::move(result), kCodeExportFailed,
                                       "导出的 .torrent 为空", "export", record);
        persist_record(record, result, batch);
        return result;
    }

    const std::string mapped_path = map_save_path(torrent->save_path, target.path_map);
    if (mapped_path.empty()) {
        result = handle_source_failure(std::move(result), kCodeAddFailed,
                                       "保存路径缺失(转移要求必带)", "prepare", record);
        persist_record(record, result, batch);
        return result;
    }
    auto fields = build_fields(*torrent, target, mapped_path, skip_check);
    record.phase = "prepared";

    if (dry_run) {
        record.status = kStatusDryRun;
        record.code = kCodeDryRun;
        record.reason = "dry-run: 已完成候选过滤、导出读取与字段映射; 未添加目标、未删除源";
        record.phase = "dry_run";
        result = make_terminal(record, kStatusDryRun, kCodeDryRun, record.reason, "dry_run", &result);
        // Dry-run must not mutate the persisted transfer state.
        return result;
    }

    auto adapter = create_adapter(target, result);
    if (!adapter) {
        record.status = kStatusFailed;
        record.code = result.code;
        record.reason = result.reason;
        record.phase = result.phase;
        persist_record(record, result, batch);
        return result;
    }

    std::string connection_error;
    try {
        adapter->test_connection();
    } catch (const std::exception& e) {
        connection_error = e.what();
    }
    if (!connection_error.empty()) {
        const std::string lowered = [&] {
            std::string text = connection_error;
            std::transform(text.begin(), text.end(), text.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            return text;
        }();
        const bool auth = connection_error.find("登录") != std::string::npos ||
                          lowered.find("login") != std::string::npos ||
                          lowered.find("401") != std::string::npos;
        result = handle_source_failure(
            std::move(result),
            auth ? kCodeAuthFailed : kCodeTargetUnavailable,
            auth ? ("目标认证失败: " + connection_error)
                 : ("目标连接失败: " + connection_error),
            "connect", record);
        persist_record(record, result, batch);
        return result;
    }

    TransferAddRequest request;
    request.torrent_bytes = std::move(torrent_bytes);
    request.fields = std::move(fields);
    request.skip_check = skip_check;
    request.probe_hash = record.source_hash;

    TransferAddResult add_result;
    try {
        add_result = adapter->add_torrent(request);
    } catch (const std::exception& e) {
        add_result = TransferAddResult::failed(e.what());
    }

    result.ignored_fields = add_result.ignored_fields;
    result.http_status = add_result.http_status;
    if (add_result.status == TransferAddStatus::Skipped) {
        record.status = kStatusSkipped;
        record.code = kCodeDuplicate;
        record.reason = add_result.reason.empty() ? "目标已存在" : add_result.reason;
        record.phase = "added";
        result = make_terminal(record, kStatusSkipped, kCodeDuplicate, record.reason, "added", &result);
        persist_record(record, result, batch);
        return result;
    }
    if (add_result.status == TransferAddStatus::Failed) {
        record.status = kStatusFailed;
        const std::string& reason = add_result.reason;
        const std::string lowered = [&] {
            std::string text = reason;
            std::transform(text.begin(), text.end(), text.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            return text;
        }();
        record.code = (add_result.http_status == 401 ||
                       add_result.http_status == 403 ||
                       reason.find("登录失败") != std::string::npos ||
                       reason.find("认证") != std::string::npos ||
                       lowered.find("login") != std::string::npos ||
                       lowered.find("401") != std::string::npos ||
                       lowered.find("403") != std::string::npos)
                          ? kCodeAuthFailed
                          : kCodeAddFailed;
        record.reason = reason.empty() ? "目标添加失败" : reason;
        record.phase = "add_failed";
        result = make_terminal(record, kStatusFailed, record.code, record.reason, "add_failed", &result);
        result.ignored_fields = add_result.ignored_fields;
        persist_record(record, result, batch);
        return result;
    }

    if (!add_result.infohash.empty()) record.source_hash = add_result.infohash;
    record.phase = "verifying";
    result.phase = "verifying";

    std::string verify_code;
    std::string verify_reason;
    if (!verify_target(*adapter, record.source_hash, result, verify_code, verify_reason)) {
        record.status = kStatusFailed;
        record.code = verify_code;
        record.reason = verify_reason;
        record.phase = result.phase;
        record.verified = false;
        result = make_terminal(record, kStatusFailed, verify_code, verify_reason, result.phase, &result);
        persist_record(record, result, batch);
        return result;
    }
    record.verified = true;

    if (target.after_state == "paused") {
        try {
            if (adapter->pause_torrent(record.source_hash)) {
                record.target_paused = true;
                result.target_paused = true;
            } else {
                result.notes.push_back("目标暂停未确认, 不影响转移结果");
            }
        } catch (const std::exception& e) {
            result.notes.push_back(std::string("目标暂停失败(不翻状态): ") + e.what());
        }
    }

    if (keep_source) {
        record.status = kStatusSuccess;
        record.code.clear();
        record.reason = "已添加并验证; 按勾选保留源种子";
        record.phase = "completed_keep_source";
        result = make_terminal(record, kStatusSuccess, "", record.reason, record.phase, &result);
        persist_record(record, result, batch);
        return result;
    }

    record.phase = "deleting_source";
    result.phase = "deleting_source";
    if (!writes_) {
        record.status = kStatusSuccess;
        record.code = kCodeSourceDeleteFailed;
        record.reason = "源删除端口未配置, 源种子已保留";
        record.phase = "source_delete_failed";
        result = make_terminal(record, kStatusSuccess, kCodeSourceDeleteFailed,
                              record.reason, record.phase, &result);
        persist_record(record, result, batch);
        return result;
    }

    const WriteReceipt receipt =
        writes_->delete_torrents({record.source_hash}, false, false);
    add_write_call(result, "delete_torrents", {record.source_hash}, false, false, receipt);

    if (receipt.ok()) {
        record.source_deleted = true;
        record.status = kStatusSuccess;
        record.code.clear();
        record.reason = "已添加、验证并删除源任务(未删除源数据文件)";
        record.phase = "completed";
    } else {
        record.source_deleted = false;
        record.status = kStatusSuccess;
        record.code = kCodeSourceDeleteFailed;
        record.reason = "源任务删除失败, 源种子与数据均保留: " + receipt.detail;
        record.phase = "source_delete_failed";
    }
    result = make_terminal(record, record.status, record.code, record.reason, record.phase, &result);
    persist_record(record, result, batch);
    return result;
}

TransferBatchResult TransferModule::run_batch(const std::string& target_name,
                                              const std::vector<std::string>& hashes,
                                              bool keep_source,
                                              bool dry_run,
                                              double now) {
    std::lock_guard<std::recursive_mutex> lock(state_mutex_);
    TransferBatchResult batch;
    batch.target_name = target_name;
    batch.dry_run = dry_run || dry_run_;
    const double timestamp = now > 0 ? now : current_time();

    std::string target_error;
    auto target = resolve_target(target_name, true, &target_error);
    if (!target) {
        batch.status = "error";
        batch.error = target_error;
        batch.state_saved = false;
        last_result_ = batch;
        return batch;
    }

    std::vector<std::string> requested;
    std::set<std::string> unique;
    for (const auto& raw : hashes) {
        const std::string hash = normalize_hash(raw);
        if (!hash.empty() && unique.insert(hash).second) requested.push_back(hash);
    }
    if (requested.empty()) {
        // Domain-level discovery is available; the HTTP command layer still
        // rejects an empty explicit selection because UI actions are hash-scoped.
        for (const auto& candidate : discover_candidates({})) {
            if (candidate.found) requested.push_back(candidate.requested_hash);
        }
    }

    batch.summary.total = static_cast<int>(requested.size());
    for (const auto& hash : requested) {
        TransferResult result = process_one(*target, hash, keep_source,
                                           batch.dry_run, timestamp, batch);
        batch.results.push_back(std::move(result));
        const auto& terminal = batch.results.back();
        if (terminal.status == kStatusSuccess) {
            ++batch.summary.success;
            if (terminal.source_deleted) ++batch.summary.source_deleted;
            if (terminal.code == kCodeSourceDeleteFailed) ++batch.summary.source_delete_failed;
        } else if (terminal.status == kStatusSkipped) {
            ++batch.summary.skipped;
        } else if (terminal.status == kStatusDryRun) {
            ++batch.summary.dry_run;
        } else {
            ++batch.summary.failed;
        }
    }

    if (!batch.state_saved) {
        batch.status = "error";
    } else if (batch.dry_run) {
        batch.status = "dry_run";
    } else {
        batch.status = "ok";
    }
    last_result_ = batch;
    return batch;
}

TransferBatchResult TransferModule::retry_failed(const std::string& target_name,
                                                  const std::vector<std::string>& hashes,
                                                  bool keep_source,
                                                  bool dry_run,
                                                  double now) {
    std::lock_guard<std::recursive_mutex> lock(state_mutex_);
    ensure_state_loaded();
    std::set<std::string> seen;
    std::vector<std::string> retry_hashes;

    auto include_failed = [&](const std::string& raw_hash) {
        const std::string hash = normalize_hash(raw_hash);
        if (hash.empty() || !seen.insert(hash).second) return;
        const auto it = state_.results.find(hash);
        if (it == state_.results.end() || it->second.status != kStatusFailed) return;
        if (!target_name.empty() && it->second.target_name != target_name) return;
        retry_hashes.push_back(hash);
    };

    if (hashes.empty()) {
        for (const auto& [hash, record] : state_.results) {
            if (record.status == kStatusFailed &&
                (target_name.empty() || record.target_name == target_name)) {
                seen.insert(hash);
                retry_hashes.push_back(hash);
            }
        }
    } else {
        for (const auto& hash : hashes) include_failed(hash);
    }

    if (retry_hashes.empty()) {
        TransferBatchResult empty;
        empty.target_name = target_name;
        empty.dry_run = dry_run || dry_run_;
        empty.status = "ok";
        empty.state_saved = true;
        last_result_ = empty;
        return empty;
    }
    return run_batch(target_name, retry_hashes, keep_source, dry_run, now);
}

TransferState TransferModule::state() const {
    std::lock_guard<std::recursive_mutex> lock(state_mutex_);
    ensure_state_loaded();
    return state_;
}

}  // namespace auto_qb::transfer
