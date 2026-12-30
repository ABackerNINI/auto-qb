#pragma once

#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::transfer {

using contracts::Torrent;
using contracts::TorrentReadModel;
using contracts::QbReadPort;
using contracts::WriteActionsPort;
using contracts::WriteReceipt;
using contracts::TransferConfigView;
using contracts::TransferTargetView;
using contracts::TransferPathMapView;

inline constexpr const char* kStateKey = "transfer";
inline constexpr const char* kStatusSuccess = "success";
inline constexpr const char* kStatusSkipped = "skipped";
inline constexpr const char* kStatusFailed = "failed";
inline constexpr const char* kStatusDryRun = "dry_run";

inline constexpr const char* kCodeBlockedState = "blocked_state";
inline constexpr const char* kCodeMissingFiles = "missing_files";
inline constexpr const char* kCodeSourceReadFailed = "source_read_failed";
inline constexpr const char* kCodeExportFailed = "export_failed";
inline constexpr const char* kCodeDuplicate = "duplicate";
inline constexpr const char* kCodeAuthFailed = "auth_failed";
inline constexpr const char* kCodeAddFailed = "add_failed";
inline constexpr const char* kCodeVerifyTimeout = "verify_timeout";
inline constexpr const char* kCodeVerifyUnsupported = "verify_unsupported";
inline constexpr const char* kCodeTargetError = "target_error";
inline constexpr const char* kCodeSourceDeleteFailed = "source_delete_failed";
inline constexpr const char* kCodeUnexpected = "unexpected";
inline constexpr const char* kCodeTargetUnavailable = "target_unavailable";
inline constexpr const char* kCodeDryRun = "dry_run";

// Python TRANSFER_FIELD_KEYS. save_path is always enabled and cannot be turned
// off by configuration.
inline const std::vector<std::string>& field_keys() {
    return contracts::transfer_field_keys();
}

inline std::map<std::string, bool> default_fields() {
    return contracts::default_transfer_fields();
}

struct TransferGate {
    bool blocked = false;
    std::string code;
    std::string reason;
};

TransferGate gate_verdict(const std::string& state);

std::string normalize_hash(std::string hash);
std::string map_save_path(const std::string& save_path,
                          const std::vector<TransferPathMapView>& rules);
std::pair<bool, std::string> decide_skip_check(double progress, bool skip_check_enabled);

struct TransferCandidate {
    std::string requested_hash;
    std::string source_hash;
    std::string state;
    double progress = 0.0;
    bool found = false;
    bool eligible = false;
    std::string code;
    std::string reason;
};

struct TransferRecord {
    std::string hash;
    std::string source_hash;
    std::string target_name;
    std::string status;
    std::string code;
    std::string reason;
    std::string phase;
    bool keep_source = false;
    bool source_deleted = false;
    bool delete_source_files = false;
    bool skip_check = false;
    bool verified = false;
    bool target_paused = false;
    bool dry_run = false;
    int attempts = 0;
    double updated_at = 0.0;

    bool operator==(const TransferRecord&) const = default;
};

struct TransferState {
    std::map<std::string, TransferRecord> results;
    double updated_at = 0.0;

    bool operator==(const TransferState&) const = default;
};

class TransferStateSlice : public contracts::StateSlice<TransferState> {
public:
    TransferState get() const override = 0;
    void set(const TransferState& value) override = 0;

    virtual bool save(const TransferState& value, std::string* error = nullptr) {
        set(value);
        if (error) error->clear();
        return true;
    }
};

class MemoryTransferStateSlice final : public TransferStateSlice {
public:
    TransferState get() const override { return state_; }
    void set(const TransferState& value) override { state_ = value; }
    bool save(const TransferState& value, std::string* error = nullptr) override {
        state_ = value;
        if (error) error->clear();
        return true;
    }

private:
    TransferState state_;
};

std::string serialize_transfer_state(const TransferState& state);
TransferState parse_transfer_state(const std::string& json_text,
                                  std::vector<std::string>* errors = nullptr);

struct TransferWriteCall {
    std::string action;
    std::vector<std::string> hashes;
    bool delete_files = false;
    bool dry_run = false;
    std::string receipt_status = "ok";
    std::string receipt_detail;
};

struct TransferResult {
    std::string hash;
    std::string source_hash;
    std::string target_name;
    std::string status;
    std::string code;
    std::string reason;
    std::string phase;
    bool ok = false;
    bool dry_run = false;
    bool keep_source = false;
    bool source_deleted = false;
    bool delete_source_files = false;
    bool skip_check = false;
    bool verified = false;
    bool target_paused = false;
    bool state_saved = false;
    int attempts = 1;
    int http_status = 0;
    std::vector<std::string> notes;
    std::vector<std::string> ignored_fields;
    std::vector<TransferWriteCall> writes;

    bool operator==(const TransferResult&) const = default;
};

struct TransferBatchSummary {
    int total = 0;
    int success = 0;
    int skipped = 0;
    int failed = 0;
    int dry_run = 0;
    int source_deleted = 0;
    int source_delete_failed = 0;
};

struct TransferBatchResult {
    // ok | dry_run | error
    std::string status = "idle";
    std::string error;
    std::string target_name;
    bool dry_run = false;
    bool state_saved = true;
    TransferBatchSummary summary;
    std::vector<TransferResult> results;

    bool operator==(const TransferBatchResult&) const = default;
};

struct TransferConfigApplyResult {
    bool ok = true;
    std::vector<std::string> errors;
};

class TransferAdapterError : public std::runtime_error {
public:
    explicit TransferAdapterError(const std::string& message) : std::runtime_error(message) {}
};

struct TransferAddRequest {
    std::vector<std::uint8_t> torrent_bytes;
    std::map<std::string, std::string> fields;
    bool skip_check = false;
    std::string probe_hash;
};

enum class TransferAddStatus { Added, Skipped, Failed };

struct TransferAddResult {
    TransferAddStatus status = TransferAddStatus::Failed;
    std::string reason;
    std::string infohash;
    std::vector<std::string> ignored_fields;
    int http_status = 0;

    bool ok() const { return status != TransferAddStatus::Failed; }
    static TransferAddResult added(std::string reason = "", std::string infohash = "",
                                   std::vector<std::string> ignored = {},
                                   int http_status = 0) {
        return {TransferAddStatus::Added, std::move(reason), std::move(infohash),
                std::move(ignored), http_status};
    }
    static TransferAddResult skipped(std::string reason = "", std::string infohash = "",
                                     std::vector<std::string> ignored = {},
                                     int http_status = 0) {
        return {TransferAddStatus::Skipped, std::move(reason), std::move(infohash),
                std::move(ignored), http_status};
    }
    static TransferAddResult failed(std::string reason = "", std::string infohash = "",
                                   std::vector<std::string> ignored = {},
                                   int http_status = 0) {
        return {TransferAddStatus::Failed, std::move(reason), std::move(infohash),
                std::move(ignored), http_status};
    }
};

struct TransferTargetTorrent {
    std::string hash;
    std::string state;
};

class TransferDownloaderPort {
public:
    virtual ~TransferDownloaderPort() = default;
    virtual std::string type() const = 0;
    virtual std::vector<std::string> capabilities() const = 0;
    // Throws TransferAdapterError for connection/auth/probe failures.
    virtual std::string test_connection() = 0;
    virtual TransferAddResult add_torrent(const TransferAddRequest& request) = 0;
    virtual bool supports_verify() const { return true; }
    // Query failure is represented by nullopt; callers poll until timeout.
    virtual std::optional<TransferTargetTorrent> find_torrent(const std::string& hash) = 0;
    // Pause failure is non-fatal after successful verification.
    virtual bool pause_torrent(const std::string& hash) = 0;
};

using TransferTargetFactory =
    std::function<std::shared_ptr<TransferDownloaderPort>(const TransferTargetView&)>;

class TransferModule final : public contracts::StageVisitor {
public:
    TransferModule();
    TransferModule(std::shared_ptr<const contracts::ConfigView> config,
                   TorrentReadModel& torrents,
                   QbReadPort& source_qb,
                   WriteActionsPort& writes,
                   TransferTargetFactory target_factory);

    static constexpr const char* module_name() { return "transfer"; }

    void configure(std::shared_ptr<const contracts::ConfigView> config);
    TransferConfigApplyResult apply_config(std::shared_ptr<const contracts::ConfigView> config);
    const TransferConfigView& config() const;

    void set_state_slice(TransferStateSlice& slice);
    void set_clock(std::function<double()> clock);
    void set_sleeper(std::function<void(double)> sleeper);
    void set_verify_timing(double timeout_seconds, double poll_interval_seconds);
    void set_dry_run(bool dry_run);

    std::vector<TransferCandidate> discover_candidates(
        const std::vector<std::string>& requested_hashes = {}) const;

    TransferBatchResult run_batch(const std::string& target_name,
                                  const std::vector<std::string>& hashes,
                                  bool keep_source = false,
                                  bool dry_run = false,
                                  double now = 0.0);

    // Explicit retry of terminal failed records. Skipped/success are not retried
    // automatically; duplicate target add is an idempotent skip and the final
    // source deletion is metadata-only.
    TransferBatchResult retry_failed(const std::string& target_name,
                                     const std::vector<std::string>& hashes = {},
                                     bool keep_source = false,
                                     bool dry_run = false,
                                     double now = 0.0);

    TransferState state() const;
    TransferBatchResult last_result() const {
        std::lock_guard<std::recursive_mutex> lock(state_mutex_);
        return last_result_;
    }
    std::optional<TransferTargetView> resolve_target(const std::string& name,
                                                     bool require_enabled,
                                                     std::string* error = nullptr) const;

    // Probe target connectivity (mirrors the Web test-connection command).
    // Enabled state is not required for a probe.  Returns {true, info} on a
    // successful connection, otherwise {false, reason}.
    std::pair<bool, std::string> probe_target(const std::string& name);

    static std::map<std::string, std::string> build_fields(
        const Torrent& torrent,
        const TransferTargetView& target,
        const std::string& mapped_save_path,
        bool skip_check);

private:
    struct PreparedJob {
        std::string hash;
        std::string source_hash;
        std::vector<std::uint8_t> torrent_bytes;
        std::map<std::string, std::string> fields;
        bool skip_check = false;
        std::string degraded_note;
    };

    double current_time() const;
    void ensure_state_loaded() const;
    TransferResult make_terminal(const TransferRecord& record,
                                 const std::string& status,
                                 const std::string& code,
                                 const std::string& reason,
                                 const std::string& phase,
                                 const TransferResult* base = nullptr) const;
    void persist_record(const TransferRecord& record, TransferResult& result,
                        TransferBatchResult& batch);
    TransferResult process_one(const TransferTargetView& target,
                               const std::string& requested_hash,
                               bool keep_source,
                               bool dry_run,
                               double now,
                               TransferBatchResult& batch);
    TransferResult handle_source_failure(TransferResult result,
                                         const std::string& code,
                                         const std::string& reason,
                                         const std::string& phase,
                                         TransferRecord& record);
    std::shared_ptr<TransferDownloaderPort> create_adapter(
        const TransferTargetView& target, TransferResult& result);
    bool verify_target(TransferDownloaderPort& adapter,
                       const std::string& source_hash,
                       TransferResult& result,
                       std::string& failure_code,
                       std::string& failure_reason);
    void add_write_call(TransferResult& result,
                        const std::string& action,
                        const std::vector<std::string>& hashes,
                        bool delete_files,
                        bool dry_run,
                        const WriteReceipt& receipt);

    std::shared_ptr<const contracts::ConfigView> config_;
    mutable std::recursive_mutex state_mutex_;
    TorrentReadModel* torrents_ = nullptr;
    QbReadPort* source_qb_ = nullptr;
    WriteActionsPort* writes_ = nullptr;
    TransferTargetFactory target_factory_;
    TransferStateSlice* state_slice_ = nullptr;
    mutable TransferState state_;
    mutable bool state_loaded_ = false;
    bool dry_run_ = false;
    double verify_timeout_ = 10.0;
    double poll_interval_ = 0.5;
    std::function<double()> clock_;
    std::function<void(double)> sleeper_;
    TransferBatchResult last_result_;
};

}  // namespace auto_qb::transfer
