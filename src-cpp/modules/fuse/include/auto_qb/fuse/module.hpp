#pragma once

#include <cstdint>
#include <ctime>
#include <functional>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::fuse {

using contracts::DownloadFuseConfigView;
using contracts::TorrentReadModel;
using contracts::WriteActionsPort;
using contracts::WriteReceipt;

inline constexpr const char* kStateKey = "download_fuse";
inline constexpr const char* kStatusArmed = "armed";
inline constexpr const char* kStatusTriggered = "triggered";
inline constexpr const char* kStatusReleased = "released";

struct FuseEntry {
    std::string hash;
    std::string status = kStatusArmed;
    std::string reason;
    std::int64_t fence_bytes = 0;
    std::int64_t original_limit_bytes = 0;
    double armed_at = 0.0;
    int confirm_count = 0;
    int rearm_count = 0;
    bool was_incomplete = false;
    bool tagged = false;

    bool operator==(const FuseEntry&) const = default;
};

struct FuseState {
    std::map<std::string, FuseEntry> entries;

    bool operator==(const FuseState&) const = default;
};

class FuseStateSlice : public contracts::StateSlice<FuseState> {
public:
    FuseState get() const override = 0;
    void set(const FuseState& value) override = 0;

    // Ledger-backed slices can override this to surface atomic persistence errors.
    virtual bool save(const FuseState& value, std::string* error = nullptr) {
        set(value);
        if (error) error->clear();
        return true;
    }
};

class MemoryFuseStateSlice final : public FuseStateSlice {
public:
    FuseState get() const override { return state_; }
    void set(const FuseState& value) override { state_ = value; }
    bool save(const FuseState& value, std::string* error = nullptr) override {
        state_ = value;
        if (error) error->clear();
        return true;
    }

private:
    FuseState state_;
};

struct FuseWriteCall {
    std::string action;
    std::vector<std::string> hashes;
    std::vector<std::string> tags;
    std::int64_t limit_bytes = 0;
    bool dry_run = false;
    std::string receipt_status = "ok";
    std::string receipt_detail;
};

struct FuseResult {
    // disabled | stopped | dry_run | ok | error | idle
    std::string status = "idle";
    std::string error;
    bool dry_run = false;
    bool state_changed = false;
    bool state_saved = false;
    int scanned = 0;
    int armed = 0;
    int adopted = 0;
    int paused = 0;
    int tagged = 0;
    int released = 0;
    int restored = 0;
    int failed = 0;
    std::vector<std::string> warnings;
    std::vector<FuseWriteCall> writes;
};

struct FuseConfigApplyResult {
    bool ok = true;
    std::vector<std::string> errors;
};

std::string serialize_fuse_state(const FuseState& state);
FuseState parse_fuse_state(const std::string& json_text, std::vector<std::string>* errors = nullptr);

FuseConfigApplyResult validate_fuse_config(const DownloadFuseConfigView& config);

bool is_complete_torrent(const contracts::Torrent& torrent);
bool is_paused_torrent(const contracts::Torrent& torrent);
std::string normalize_hash(std::string hash);

class FuseModule final : public contracts::StageVisitor {
public:
    FuseModule(std::shared_ptr<const contracts::ConfigView> config,
               TorrentReadModel& torrents,
               WriteActionsPort& writes);

    static constexpr const char* module_name() { return "fuse"; }
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"download_fuse"}};
    }

    void configure(std::shared_ptr<const contracts::ConfigView> config);
    // Invalid complete download_fuse configuration is rejected and the previous
    // configuration remains active.
    FuseConfigApplyResult apply_config(std::shared_ptr<const contracts::ConfigView> config);

    void set_clock(std::function<double()> clock);
    void set_state_slice(FuseStateSlice& state_slice);
    void set_dry_run(bool dry_run);
    void start();
    void stop();
    bool running() const { return running_; }
    bool enabled() const;
    std::shared_ptr<const contracts::ConfigView> config_view() const { return config_; }
    const DownloadFuseConfigView& config() const;
    FuseState state() const;

    // Automatic post-sync scan. `now <= 0` uses the injected/system clock.
    FuseResult run(double now = 0.0, bool dry_run_override = false);
    FuseResult scan(double now = 0.0, bool dry_run_override = false) {
        return run(now, dry_run_override);
    }

    // Explicit release. An empty hash list releases every non-released entry.
    FuseResult release(const std::vector<std::string>& hashes = {},
                       bool dry_run = false,
                       double now = 0.0);

    void on_post(const contracts::Post& event) override;

private:
    struct Planning {
        std::vector<std::string> arm;
        std::vector<std::string> pause;
        std::vector<std::string> add_tags;
        std::vector<std::string> remove_tags;
        std::map<std::int64_t, std::vector<std::string>> restore_limits;
    };

    double current_time() const;
    void ensure_state_loaded();
    void reset_transient_state();
    FuseResult execute_scan(FuseState& candidate, Planning plan, double now, bool dry_run);
    FuseResult execute_release(FuseState& candidate, Planning plan, bool dry_run);
    FuseWriteCall record_write(const std::string& action,
                                const std::vector<std::string>& hashes,
                                const std::vector<std::string>& tags,
                                std::int64_t limit_bytes,
                                bool dry_run,
                                const WriteReceipt& receipt);
    bool persist_state(const FuseState& candidate, FuseResult& result, bool immediate);
    void rollback_state(const FuseState& previous,
                        const std::map<std::string, int>& previous_streaks);
    void scan_unmanaged(const std::string& hash,
                        const contracts::Torrent& torrent,
                        std::int64_t dl_limit,
                        std::int64_t download_speed,
                        double now,
                        FuseState& state,
                        std::map<std::string, int>& streaks,
                        Planning& plan,
                        FuseResult& counters);
    void advance_armed(const std::string& hash,
                       const contracts::Torrent& torrent,
                       FuseEntry& entry,
                       std::int64_t dl_limit,
                       std::int64_t download_speed,
                       double now,
                       FuseState& state,
                       std::map<std::string, int>& streaks,
                       Planning& plan);
    void advance_triggered(const std::string& hash,
                           const contracts::Torrent& torrent,
                           FuseEntry& entry,
                           std::int64_t download_speed,
                           double now,
                           Planning& plan);
    void advance_released(const std::string& hash,
                          const contracts::Torrent& torrent,
                          FuseEntry& entry,
                          std::int64_t download_speed,
                          std::int64_t dl_limit,
                          double now,
                          FuseState& state,
                          Planning& plan);

    std::shared_ptr<const contracts::ConfigView> config_;
    TorrentReadModel& torrents_;
    WriteActionsPort& writes_;
    FuseStateSlice* state_slice_ = nullptr;
    FuseState state_;
    std::map<std::string, int> streaks_;
    // Successful pause writes wait for the next snapshot to show paused state.
    // This is the fuse-local equivalent of Python's bounded own-write registry;
    // the 10s TTL mirrors the torrent store's _OWN_WRITE_TTL.
    std::map<std::string, double> pause_pending_until_;
    std::function<double()> clock_;
    bool dry_run_ = false;
    bool running_ = false;
    bool state_loaded_ = false;
    bool tag_warning_logged_ = false;
    FuseResult last_result_;
};

}  // namespace auto_qb::fuse
