#include "auto_qb/sync_pipeline/sync_pipeline.hpp"

#include <algorithm>

namespace auto_qb::sync_pipeline {

namespace {

// No per-subscriber isolation (ARCHITECTURE.md section 1, invariant 3): a visitor
// exception aborts the remaining callbacks of the current stage and propagates
// unchanged. The runtime main loop catches and logs it, skips the rest of this
// tick's teardown, and recovers on the next tick.
template <typename Notify>
void notify_each(const std::vector<contracts::StageVisitor*>& visitors, Notify&& notify) {
    for (auto* visitor : visitors) {
        notify(*visitor);
    }
}

}  // namespace

void StageBoard::subscribe(contracts::StageVisitor& visitor) {
    if (std::find(visitors_.begin(), visitors_.end(), &visitor) == visitors_.end()) visitors_.push_back(&visitor);
}

void StageBoard::emit_full_round(bool dry_run) {
    notify_each(visitors_, [&](auto& v) { v.on_full_round({dry_run}); });
}

void StageBoard::emit_transitions(const std::vector<std::string>& ids) {
    notify_each(visitors_, [&](auto& v) { v.on_transitions({ids}); });
}

void StageBoard::emit_events_removed(const std::vector<std::string>& names) {
    notify_each(visitors_, [&](auto& v) { v.on_events_removed({names}); });
}

void StageBoard::emit_new_torrents_observed(const std::vector<std::string>& ids) {
    notify_each(visitors_, [&](auto& v) { v.on_new_torrents_observed({ids}); });
}

void StageBoard::emit_events_added(const std::vector<std::string>& names) {
    notify_each(visitors_, [&](auto& v) { v.on_events_added({names}); });
}

void StageBoard::emit_torrent_added(const std::string& id, bool dry_run) {
    notify_each(visitors_, [&](auto& v) { v.on_torrent_added({id, dry_run}); });
}

void StageBoard::emit_removed_scan(const std::vector<std::string>& ids) {
    notify_each(visitors_, [&](auto& v) { v.on_removed_scan({ids}); });
}

void StageBoard::emit_queue_rebuilt() {
    notify_each(visitors_, [&](auto& v) { v.on_queue_rebuilt({}); });
}

void StageBoard::emit_post() {
    notify_each(visitors_, [&](auto& v) { v.on_post({}); });
}

SyncPipeline::SyncPipeline(contracts::QbReadPort& qb, contracts::TorrentMutations& store, StageBoard& board)
    : qb_(qb), store_(store), board_(board) {}

contracts::SyncResult SyncPipeline::run_once(bool dry_run) {
    // 入口兜底: 首代位不应残留 true(异常中断路径下一轮前复位)。
    if (rounds_ == 0) site_provisional_.store(false, std::memory_order_relaxed);
    board_.emit_full_round(dry_run);
    const bool first_round = (rounds_ == 0);
    auto result = qb_.sync_maindata(rid_, full_update_);
    // Compare against the pre-apply snapshot: incremental sync carries changed existing torrents too.
    const auto before = store_.snapshot();
    std::vector<std::string> added;
    for (const auto& [id, torrent] : result.torrents) {
        if (result.full_update || !before->find(id)) added.push_back(id);
    }
    std::sort(added.begin(), added.end());
    store_.apply_sync(result);
    ++rounds_;  // 仅 apply_sync 成功后记为一个成功轮; 上方 sync_maindata 抛异常则不进此步。

    // 首轮 apply 成功之后置 provisional(随后相位期间 HTTP 读线程可见), emit_post 之前翻假;
    // 对齐 Python: True 仅「启动首轮提前发布的基础代」, 下一代正常发布转 false。C++ 无代缓存,
    // 以同步窗口内的原子位等价表达。
    if (first_round) site_provisional_.store(true, std::memory_order_relaxed);

    // Details are fetched on demand by consumers (e.g. maintenance episode tags only when
    // add_episode_tags.enabled) through the QbReadPort cache; no unconditional prefetch here.
    // This avoids blocking the main tick and amplifying qB requests when no consumer needs them.
    try {
        board_.emit_transitions(added);
        board_.emit_events_removed(result.removed);
        board_.emit_new_torrents_observed(added);
        board_.emit_events_added(added);
        for (const auto& id : added) board_.emit_torrent_added(id, dry_run);
        board_.emit_removed_scan(result.removed);
        board_.emit_post();
    } catch (...) {
        // 相位 visitor 抛异常: 保持顶部「异常原样传播」语义, 但首代位必须翻回 false, 不能 sticky true
        // 压暗前端/压空告警; rounds_ 已自增, 后续轮不再判首代。
        if (first_round) site_provisional_.store(false, std::memory_order_relaxed);
        throw;
    }

    if (first_round) site_provisional_.store(false, std::memory_order_relaxed);

    rid_ = result.rid;
    full_update_ = false;
    return result;
}

}  // namespace auto_qb::sync_pipeline