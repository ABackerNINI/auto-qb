#include "auto_qb/write_actions/write_actions.hpp"

#include <stdexcept>

namespace auto_qb::write_actions {

WriteActions::WriteActions(qb_client::QbClient& qb, contracts::TorrentMutations& store)
    : qb_(qb), store_(store) {}

contracts::WriteReceipt WriteActions::add_tags(const std::vector<contracts::TorrentId>& hashes,
                                               const std::vector<std::string>& tags, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "add_tags";
    if (hashes.empty() || tags.empty()) {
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
        qb_.add_tags(hashes, tags);
        store_.apply_add_tags(hashes, tags);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

contracts::WriteReceipt WriteActions::delete_torrents(const std::vector<contracts::TorrentId>& hashes,
                                                      bool delete_files, bool dry_run) {
    contracts::WriteReceipt receipt;
    receipt.action = "delete";
    if (hashes.empty()) {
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
        qb_.delete_torrents(hashes, delete_files);
        receipt.status = "ok";
        return receipt;
    } catch (const std::exception& e) {
        receipt.status = "error";
        receipt.detail = e.what();
        return receipt;
    }
}

}  // namespace auto_qb::write_actions