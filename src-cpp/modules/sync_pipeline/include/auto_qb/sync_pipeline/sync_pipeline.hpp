#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/types.hpp"

namespace auto_qb::sync_pipeline {

class StageBoard : public contracts::StageBus {
public:
    void subscribe(contracts::StageVisitor& visitor) override;

    void emit_full_round(bool dry_run);
    void emit_transitions(const std::vector<std::string>& ids);
    void emit_events_removed(const std::vector<std::string>& names);
    void emit_new_torrents_observed(const std::vector<std::string>& ids);
    void emit_events_added(const std::vector<std::string>& names);
    void emit_torrent_added(const std::string& id, bool dry_run);
    void emit_removed_scan(const std::vector<std::string>& ids);
    void emit_post();

private:
    std::vector<contracts::StageVisitor*> visitors_;
};

class SyncPipeline {
public:
    SyncPipeline(contracts::QbReadPort& qb, contracts::TorrentMutations& store, StageBoard& board);

    contracts::SyncResult run_once(bool dry_run);

    [[nodiscard]] std::int64_t rid() const { return rid_; }
    [[nodiscard]] bool full_update() const { return full_update_; }

private:
    contracts::QbReadPort& qb_;
    contracts::TorrentMutations& store_;
    StageBoard& board_;
    std::int64_t rid_ = 0;
    bool full_update_ = true;
};

}  // namespace auto_qb::sync_pipeline