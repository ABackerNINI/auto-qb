#pragma once

#include <cstdint>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/ports.hpp"

namespace auto_qb::torrent_store {

// A2: every write publishes a new immutable Snapshot. Only records that
// actually change are cloned; the rest keep their shared handle.
class TorrentStore : public contracts::TorrentReadModel, public contracts::TorrentMutations {
public:
    TorrentStore();

    std::shared_ptr<const contracts::Snapshot> snapshot() const override;
    contracts::TorrentRef find(const contracts::TorrentId& id) const override;
    std::set<std::string> all_categories() const override;
    std::set<std::string> all_tags() const override;
    std::map<std::string, std::string> category_paths() const;

    void apply_sync(const contracts::SyncResult& result) override;
    void apply_add_tags(const std::vector<contracts::TorrentId>& ids,
                        const std::vector<std::string>& tags) override;
    void apply_remove_tags(const std::vector<contracts::TorrentId>& ids,
                           const std::vector<std::string>& tags) override;
    void apply_set_category(const std::vector<contracts::TorrentId>& ids, const std::string& category) override;
    void apply_set_download_limit(const std::vector<contracts::TorrentId>& ids,
                                  std::int64_t bytes_per_second) override;
    void apply_set_upload_limit(const std::vector<contracts::TorrentId>& ids,
                                std::int64_t bytes_per_second) override;
    void apply_add_category(const std::string& category) override;
    void apply_set_category_path(const std::string& category, const std::string& path);
    void apply_remove_categories(const std::vector<std::string>& names);
    void apply_add_tags(const std::vector<std::string>& tags);
    void apply_delete_tags(const std::vector<std::string>& tags) override;
    void apply_remove(const std::vector<contracts::TorrentId>& ids) override;
    void clear();

private:
    mutable std::mutex mutex_;
    std::shared_ptr<const contracts::Snapshot> snapshot_;
    std::set<std::string> categories_;
    std::map<std::string, std::string> category_paths_;
    std::set<std::string> tags_;
};

}  // namespace auto_qb::torrent_store
