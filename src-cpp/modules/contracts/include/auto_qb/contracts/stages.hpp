#pragma once

#include <string>
#include <vector>

namespace auto_qb::contracts {

struct FullRound {
    bool dry_run = false;
};

struct Transitions {
    std::vector<std::string> ids;
};

struct EventsRemoved {
    std::vector<std::string> names;
};

struct NewTorrentsObserved {
    std::vector<std::string> ids;
};

struct EventsAdded {
    std::vector<std::string> names;
};

struct TorrentAdded {
    std::string id;
    bool dry_run = false;
};

struct RemovedScan {
    std::vector<std::string> ids;
};

struct Post {};

struct QueueRebuilt {};
struct RuntimeRebuilt {};
struct Synced {};

class StageVisitor {
public:
    virtual ~StageVisitor() = default;
    virtual void on_full_round(const FullRound&) {}
    virtual void on_transitions(const Transitions&) {}
    virtual void on_events_removed(const EventsRemoved&) {}
    virtual void on_new_torrents_observed(const NewTorrentsObserved&) {}
    virtual void on_events_added(const EventsAdded&) {}
    virtual void on_torrent_added(const TorrentAdded&) {}
    virtual void on_removed_scan(const RemovedScan&) {}
    virtual void on_queue_rebuilt(const QueueRebuilt&) {}
    virtual void on_post(const Post&) {}
};

class StageBus {
public:
    virtual ~StageBus() = default;
    virtual void subscribe(StageVisitor& visitor) = 0;
};

}  // namespace auto_qb::contracts