#pragma once

#include <cstdint>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/platform/http_client.hpp"

namespace auto_qb::qb_client {

class QbClient : public contracts::QbReadPort {
public:
    explicit QbClient(contracts::QbConfigView config);

    void authenticate();
    contracts::SyncResult sync_maindata(std::int64_t rid, bool full_update) override;
    std::string webapi_version() override;
    void invalidate_version_cache();

    void add_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags);
    void delete_torrents(const std::vector<std::string>& hashes, bool delete_files);

    [[nodiscard]] int request_count() const { return request_count_; }
    [[nodiscard]] int version_request_count() const { return version_request_count_; }

private:
    std::map<std::string, std::string> auth_headers() const;
    platform::HttpResponse request_get(const std::string& path);
    platform::HttpResponse request_post(const std::string& path, const std::map<std::string, std::string>& form);
    static std::string extract_cookie(const std::map<std::string, std::string>& headers);

    contracts::QbConfigView config_;
    platform::HttpClient http_;
    mutable std::mutex mutex_;
    std::string cookie_;
    std::string cached_version_;
    bool authenticated_ = false;
    int request_count_ = 0;
    int version_request_count_ = 0;
};

}  // namespace auto_qb::qb_client