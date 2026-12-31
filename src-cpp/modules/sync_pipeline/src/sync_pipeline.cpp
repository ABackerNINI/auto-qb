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

void StageBoard::emit_post() {
    notify_each(visitors_, [&](auto& v) { v.on_post({}); });
}

SyncPipeline::SyncPipeline(contracts::QbReadPort& qb, contracts::TorrentMutations& store, StageBoard& board)
    : qb_(qb), store_(store), board_(board) {}

contracts::SyncResult SyncPipeline::run_once(bool dry_run) {
    board_.emit_full_round(dry_run);
    auto result = qb_.sync_maindata(rid_, full_update_);
    // Compare against the pre-apply snapshot: incremental sync carries changed existing torrents too.
    const auto before = store_.snapshot();
    std::vector<std::string> added;
    for (const auto& [id, torrent] : result.torrents) {
        if (result.full_update || !before->find(id)) added.push_back(id);
    }
    std::sort(added.begin(), added.end());
    store_.apply_sync(result);

    // Details are fetched on demand by consumers (e.g. maintenance episode tags only when
    // add_episode_tags.enabled) through the QbReadPort cache; no unconditional prefetch here.
    // This avoids blocking the main tick and amplifying qB requests when no consumer needs them.
    board_.emit_transitions(added);
    board_.emit_events_removed(result.removed);
    board_.emit_new_torrents_observed(added);
    board_.emit_events_added(added);
    for (const auto& id : added) board_.emit_torrent_added(id, dry_run);
    board_.emit_removed_scan(result.removed);
    board_.emit_post();

    rid_ = result.rid;
    full_update_ = false;
    return result;
}

}  // namespace auto_qb::sync_pipeline