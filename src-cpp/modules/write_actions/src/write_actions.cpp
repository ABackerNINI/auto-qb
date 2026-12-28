#include "auto_qb/write_actions/write_actions.hpp"

#include <algorithm>
#include <stdexcept>

namespace auto_qb::write_actions {

namespace {

std::vector<std::string> clean_hashes(const std::vector<contracts::TorrentId>& hashes) {
    std::vector<std::string> out;
    for (const auto& h : hashes) {
        if (!h.empty()) out.push_back(h);
    }
    return out;
}

}  // namespace

WriteActions::WriteActions(qb_client::QbClient& qb, contracts::TorrentMutations& store)
    : qb_(qb), store_(store) {}

contracts::WriteReceipt WriteActions::add_tags(const std::vector<contracts::TorrentId>& hashes,
                                               const std::vector<std::string>& tags, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "add_tags";
    const auto clean = clean_hashes(hashes);
    if (clean.empty() || tags.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.add_tags(clean, tags);
        store_.apply_add_tags(clean, tags);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::remove_tags(const std::vector<contracts::TorrentId>& hashes,
                                                  const std::vector<std::string>& tags, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "remove_tags";
    const auto clean = clean_hashes(hashes);
    if (clean.empty() || tags.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.remove_tags(clean, tags);
        store_.apply_remove_tags(clean, tags);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::delete_tags(const std::vector<std::string>& tags, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "delete_tags";
    if (tags.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.delete_tags(tags);
        store_.apply_delete_tags(tags);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::create_category(const std::string& category, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "create_category";
    if (category.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.create_category(category);
        store_.apply_add_category(category);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::set_category(const std::vector<contracts::TorrentId>& hashes,
                                                   const std::string& category, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "set_category";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.set_category(clean, category);
        store_.apply_set_category(clean, category);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::pause_torrents(const std::vector<contracts::TorrentId>& hashes, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "pause";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.pause_torrents(clean);
        // Pause/resume are pure qB writes: snapshot state is driven by the next real sync.
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::resume_torrents(const std::vector<contracts::TorrentId>& hashes, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "resume";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.resume_torrents(clean);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::set_location(const std::vector<contracts::TorrentId>& hashes,
                                                   const std::string& location, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "set_location";
    const auto clean = clean_hashes(hashes);
    if (clean.empty() || location.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.set_location(clean, location);
        // save_path is updated by the next real sync (it is also a grouping key input).
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::reannounce_torrents(
    const std::vector<contracts::TorrentId>& hashes, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "reannounce";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.reannounce(clean);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::set_upload_limit(
    const std::vector<contracts::TorrentId>& hashes, int bytes_per_second, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "set_upload_limit";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    try {
        qb_.set_upload_limit(clean, limit);
        store_.apply_set_upload_limit(clean, limit);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::set_download_limit(
    const std::vector<contracts::TorrentId>& hashes, int bytes_per_second, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "set_download_limit";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    try {
        qb_.set_download_limit(clean, limit);
        store_.apply_set_download_limit(clean, limit);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::set_global_speed_limits(
    const contracts::GlobalSpeedWriteRequest& request, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "set_global_speed_limits";
    if (!request.upload_kib_per_second.has_value() &&
        !request.download_kib_per_second.has_value()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.set_global_speed_limits(request.upload_kib_per_second,
                                    request.download_kib_per_second);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::set_global_speed_limits(
    std::optional<int> upload_kib_per_second, std::optional<int> download_kib_per_second,
    bool dry_run) {
    contracts::GlobalSpeedWriteRequest request;
    request.upload_kib_per_second = upload_kib_per_second;
    request.download_kib_per_second = download_kib_per_second;
    return set_global_speed_limits(request, dry_run);
}

contracts::WriteReceipt WriteActions::delete_torrents(const std::vector<contracts::TorrentId>& hashes,
                                                      bool delete_files, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "delete";
    const auto clean = clean_hashes(hashes);
    if (clean.empty()) {
        receipt.status = "ok";
        receipt.detail = "noop";
        return receipt;
    }
    if (dry_run) {
        receipt.status = "ok";
        receipt.detail = "dry_run";
        return receipt;
    }
    try {
        qb_.delete_torrents(clean, delete_files);
        store_.apply_remove(clean);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

}  // namespace auto_qb::write_actions