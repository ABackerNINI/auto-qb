#pragma once

#include <atomic>
#include <cstdint>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/platform/http_client.hpp"

namespace auto_qb::qb_client {

// Alternative global speed limits reported by qB app/preferences, in KiB/s.
struct AltSpeedLimits {
    std::int64_t upload_kib = 0;
    std::int64_t download_kib = 0;
};

class QbClient : public contracts::QbReadPort, public contracts::SpeedLimitReadPort {
public:
    explicit QbClient(contracts::QbConfigView config);

    void authenticate();
    contracts::SyncResult sync_maindata(std::int64_t rid, bool full_update) override;
    std::string webapi_version() override;
    std::vector<contracts::TorrentFile> torrents_files(const contracts::TorrentId& id) override;
    std::vector<contracts::TrackerEntry> torrents_trackers(const contracts::TorrentId& id) override;
    std::vector<contracts::Torrent> torrents_info() override;
    // 按 hash 直查 qB 是否存在该种子(会话级事实, 不经本地快照)。查询失败返回 nullopt,
    // 不假存在; 命中返回 true, 未命中 false。
    std::optional<bool> torrent_present(const contracts::TorrentId& id);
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
    void create_tags(const std::vector<std::string>& tags);
    void create_category(const std::string& category, const std::string& save_path = "");
    void edit_category(const std::string& name, const std::string& save_path);
    void remove_categories(const std::vector<std::string>& names);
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

    // qB WebUI API reads (matching src/auto_qb/core/qbapi.py contracts).
    // server_state is merged from sync/maindata payloads; null until synced.
    contracts::WebJson server_state() const;
    // Raw pass-through reads for detail drawer subresources (no typed loss).
    contracts::WebJson torrents_files_json(const contracts::TorrentId& id);
    contracts::WebJson torrents_trackers_json(const contracts::TorrentId& id);
    contracts::WebJson app_preferences_json();
    contracts::WebJson sync_torrent_peers(const contracts::TorrentId& id);
    std::map<std::string, std::string> categories() override;
    std::vector<std::string> tags() override;
    std::optional<int> speed_limits_mode();
    std::optional<AltSpeedLimits> alt_speed_limits();
    // Live qB main (global) limits from transfer uploadLimit/downloadLimit,
    // normalized to KiB/s (<=0 -> 0 unlimited). Mirrors Python
    // qbapi.get_global_speed_limits.
    std::optional<std::pair<std::int64_t, std::int64_t>> global_speed_limits_kib();

    // qB WebUI API writes (same error/reauth semantics as post_write).
    void reannounce(const std::vector<std::string>& hashes);
    void recheck(const std::vector<std::string>& hashes);
    void set_upload_limit(const std::vector<std::string>& hashes, std::int64_t bytes_per_second);
    void rename(const std::string& hash, const std::string& name);
    // action: top / up / down / bottom (Python _QUEUE_ACTIONS).
    void queue(const std::vector<std::string>& hashes, const std::string& action);
    void toggle_force_start(const std::vector<std::string>& hashes, bool enabled);
    void set_auto_tmm(const std::vector<std::string>& hashes, bool enabled);
    void add_trackers(const std::string& hash, const std::vector<std::string>& urls);
    void remove_trackers(const std::string& hash, const std::vector<std::string>& urls);
    void file_priority(const std::string& hash, const std::vector<int>& indices, int priority);
    void rename_file(const std::string& hash, const std::string& old_path,
                     const std::string& new_path);
    void rename_folder(const std::string& hash, const std::string& old_path,
                       const std::string& new_path);
    void set_share_limits(const std::vector<std::string>& hashes, double ratio_limit,
                          std::int64_t seeding_time_limit,
                          std::int64_t inactive_seeding_time_limit,
                          const std::string& share_limits_mode = "Default",
                          const std::string& share_limit_action = "Default");
    void toggle_alt_speed();
    void set_alt_speed_limits(std::optional<int> upload_kib,
                              std::optional<int> download_kib);
    void app_shutdown();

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
    contracts::WebJson server_state_ = nullptr;
};

}  // namespace auto_qb::qb_client