#pragma once

#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/qb_client/qb_client.hpp"

namespace auto_qb::write_actions {

class WriteActions : public contracts::WriteActionsPort {
public:
    WriteActions(qb_client::QbClient& qb, contracts::TorrentMutations& store);

    contracts::WriteReceipt add_tags(const std::vector<contracts::TorrentId>& hashes,
                                     const std::vector<std::string>& tags, bool dry_run) override;
    contracts::WriteReceipt remove_tags(const std::vector<contracts::TorrentId>& hashes,
                                        const std::vector<std::string>& tags, bool dry_run) override;
    contracts::WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry_run) override;
    contracts::WriteReceipt create_category(const std::string& category, bool dry_run) override;
    contracts::WriteReceipt set_category(const std::vector<contracts::TorrentId>& hashes,
                                         const std::string& category, bool dry_run) override;
    contracts::WriteReceipt pause_torrents(const std::vector<contracts::TorrentId>& hashes, bool dry_run) override;
    contracts::WriteReceipt resume_torrents(const std::vector<contracts::TorrentId>& hashes, bool dry_run) override;
    contracts::WriteReceipt set_location(const std::vector<contracts::TorrentId>& hashes,
                                         const std::string& location, bool dry_run) override;
    contracts::WriteReceipt reannounce_torrents(const std::vector<contracts::TorrentId>& hashes,
                                                bool dry_run) override;
    contracts::WriteReceipt set_upload_limit(const std::vector<contracts::TorrentId>& hashes,
                                             int bytes_per_second, bool dry_run) override;
    contracts::WriteReceipt set_download_limit(const std::vector<contracts::TorrentId>& hashes,
                                               int bytes_per_second, bool dry_run) override;
    contracts::WriteReceipt delete_torrents(const std::vector<contracts::TorrentId>& hashes, bool delete_files,
                                            bool dry_run) override;
    contracts::WriteReceipt set_global_speed_limits(
        const contracts::GlobalSpeedWriteRequest& request, bool dry_run) override;
    contracts::WriteReceipt set_global_speed_limits(std::optional<int> upload_kib_per_second,
                                                    std::optional<int> download_kib_per_second,
                                                    bool dry_run = false);

private:
    qb_client::QbClient& qb_;
    contracts::TorrentMutations& store_;
};

}  // namespace auto_qb::write_actions