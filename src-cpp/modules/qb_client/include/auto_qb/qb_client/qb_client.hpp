#pragma once

#include <atomic>
#include <cstdint>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/platform/http_client.hpp"

namespace auto_qb::qb_client {

class QbClient : public contracts::QbReadPort, public contracts::SpeedLimitReadPort {
public:
    explicit QbClient(contracts::QbConfigView config);

    void authenticate();
    contracts::SyncResult sync_maindata(std::int64_t rid, bool full_update) override;
    std::string webapi_version() override;
    std::vector<contracts::TorrentFile> torrents_files(const contracts::TorrentId& id) override;
    std::vector<contracts::TrackerEntry> torrents_trackers(const contracts::TorrentId& id) override;
    std::vector<contracts::Torrent> torrents_info() override;
    std::vector<std::uint8_t> export_torrent(const contracts::TorrentId& id) override;
    void add_torrent_file(const std::vector<std::uint8_t>& torrent_bytes,
                          const std::map<std::string, std::string>& fields,
                          bool skip_check);
    void prefetch_details(const std::vector<contracts::TorrentId>& ids) override;
    void invalidate_version_cache();
    void invalidate_torrent_cache(const contracts::TorrentId& id);

    void add_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags);
    void remove_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags);
    void delete_tags(const std::vector<std::string>& tags);
    void create_category(const std::string& category);
    void set_category(const std::vector<std::string>& hashes, const std::string& category);
    void pause_torrents(const std::vector<std::string>& hashes);
    void resume_torrents(const std::vector<std::string>& hashes);
    void set_location(const std::vector<std::string>& hashes, const std::string& location);
    void delete_torrents(const std::vector<std::string>& hashes, bool delete_files);
    void set_download_limit(const std::vector<std::string>& hashes, std::int64_t bytes_per_second);
    void set_super_seeding(const std::vector<std::string>& hashes, bool enabled);
    std::optional<contracts::GlobalSpeedLimits> global_speed_limits() override;
    void set_global_speed_limits(std::optional<int> upload_kib_per_second,
                                  std::optional<int> download_kib_per_second);

    [[nodiscard]] int request_count() const { return request_count_.load(); }
    [[nodiscard]] int version_request_count() const { return version_request_count_.load(); }

private:
    std::map<std::string, std::string> auth_headers() const;
    platform::HttpResponse request_get(const std::string& path);
    platform::HttpResponse request_post(const std::string& path, const std::map<std::string, std::string>& form);
    platform::HttpResponse get_with_reauth(const std::string& path);
    void post_write(const std::string& path, const std::map<std::string, std::string>& form,
                    const std::string& label);
    void ensure_authenticated();
    static std::string extract_cookie(const std::map<std::string, std::string>& headers);
    static std::string join_hashes(const std::vector<std::string>& hashes);

    contracts::QbConfigView config_;
    platform::HttpClient http_;
    mutable std::recursive_mutex mutex_;
    std::string cookie_;
    std::string cached_version_;
    bool authenticated_ = false;
    std::atomic<int> request_count_{0};
    std::atomic<int> version_request_count_{0};
    mutable std::mutex cache_mutex_;
    std::map<std::string, std::vector<contracts::TorrentFile>> files_cache_;
    std::map<std::string, std::vector<contracts::TrackerEntry>> trackers_cache_;
};

}  // namespace auto_qb::qb_client