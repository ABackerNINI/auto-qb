#pragma once

#include <cstdint>
#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/ops/module.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/qb_client/qb_client.hpp"

namespace auto_qb::app {

// Real OpsPort adapter over the composition-layer QbClient.
// Phase-machine side effects (export/backup/delete/readd/tag/start) go through this
// port; every call is bounded and failures are reported as false/nullopt so the
// module retries/settles rather than throwing out of the main loop.
class QbOpsPort final : public ops::OpsPort {
public:
    QbOpsPort(qb_client::QbClient& qb, std::string backup_dir)
        : qb_(qb), backup_dir_(std::move(backup_dir)) {}

    std::optional<std::string> export_torrent(const std::string& hash) override {
        try {
            const auto bytes = qb_.export_torrent(hash);
            if (bytes.empty()) return std::nullopt;
            return std::string(bytes.begin(), bytes.end());
        } catch (...) { return std::nullopt; }
    }

    std::optional<std::string> save_backup(const std::string& hash,
                                           const std::string& data) override {
        try {
            const auto dir = std::filesystem::path(backup_dir_) / "skip-check-backup";
            platform::ensure_directory(dir);
            const auto path = dir / (hash + ".torrent");
            platform::atomic_write_file(path, data);
            return path.string();
        } catch (...) { return std::nullopt; }
    }

    void remove_backup(const std::string& path) override {
        try { std::filesystem::remove(std::filesystem::path(path)); } catch (...) {}
    }

    bool delete_torrent(const std::string& hash) override {
        try { qb_.delete_torrents({hash}, false); return true; } catch (...) { return false; }
    }

    // 存在性走 qB 直查(会话级事实, 不经本地快照); 查询失败返回 nullopt, 不假存在。
    std::optional<bool> torrent_exists(const std::string& hash) override {
        try { return qb_.torrent_present(hash); }
        catch (...) { return std::nullopt; }
    }

    bool add_torrent(const std::string&, const std::string& data,
                     const ops::SkipReaddOptions& o) override {
        try {
            std::map<std::string, std::string> fields;
            if (!o.save_path.empty()) fields["savepath"] = o.save_path;
            if (!o.category.empty()) fields["category"] = o.category;
            if (!o.tags.empty()) {
                std::string joined;
                for (const auto& t : o.tags) joined += (joined.empty() ? "" : ",") + t;
                fields["tags"] = joined;
            }
            fields["paused"] = o.is_stopped ? "true" : "false";
            if (o.seq_dl) fields["sequentialDownload"] = "true";
            if (o.first_last_piece_priority) fields["firstLastPiecePrio"] = "true";
            if (!o.content_layout.empty()) fields["contentLayout"] = o.content_layout;
            if (o.up_limit > 0) fields["upLimit"] = std::to_string(o.up_limit);
            if (o.dl_limit > 0) fields["dlLimit"] = std::to_string(o.dl_limit);
            // 分享限制回传(对齐 Python skip_readd_kwargs); -1/空 = 跟随全局, 不发该字段。
            if (o.ratio_limit >= 0.0) fields["ratioLimit"] = std::to_string(o.ratio_limit);
            if (o.seeding_time_limit >= 0) fields["seedingTimeLimit"] = std::to_string(o.seeding_time_limit);
            if (o.inactive_seeding_time_limit >= 0) {
                fields["inactiveSeedingTimeLimit"] = std::to_string(o.inactive_seeding_time_limit);
            }
            // 边界: share_limit_action/share_limits_mode 当前无源面填充, 空串保持省略;
            // 有上游来源后再下发, 不对默认值做兜底。
            if (!o.share_limit_action.empty()) fields["shareLimitAction"] = o.share_limit_action;
            if (!o.share_limits_mode.empty()) fields["shareLimitsMode"] = o.share_limits_mode;
            const std::vector<std::uint8_t> bytes(data.begin(), data.end());
            qb_.add_torrent_file(bytes, fields, o.is_skip_checking);
            return true;
        } catch (...) { return false; }
    }

    bool add_tags(const std::string& hash, const std::vector<std::string>& tags) override {
        try { qb_.add_tags({hash}, tags); return true; } catch (...) { return false; }
    }

    bool start_torrent(const std::string& hash) override {
        try { qb_.resume_torrents({hash}); return true; } catch (...) { return false; }
    }

private:
    qb_client::QbClient& qb_;
    std::string backup_dir_;
};

}  // namespace auto_qb::app
