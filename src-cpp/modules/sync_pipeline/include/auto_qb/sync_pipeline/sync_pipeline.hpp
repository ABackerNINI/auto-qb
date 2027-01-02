#pragma once

#include <atomic>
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
    void emit_queue_rebuilt();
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
    // 本代是否为启动首轮提前发布的 provisional 基础代(对齐 Python site_provisional)。
    // 仅首轮 apply_sync 成功之后、emit_post 之前的相位窗口内为 true; 此后恒 false。
    // HTTP 读线程跨线程读取, 用原子位。
    [[nodiscard]] bool site_provisional() const {
        return site_provisional_.load(std::memory_order_relaxed);
    }

private:
    contracts::QbReadPort& qb_;
    contracts::TorrentMutations& store_;
    StageBoard& board_;
    std::int64_t rid_ = 0;
    bool full_update_ = true;
    std::size_t rounds_ = 0;
    std::atomic<bool> site_provisional_{false};
};

}  // namespace auto_qb::sync_pipeline