#include "app.hpp"

#include <CLI/CLI.hpp>

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/config_runtime/config_persistence.hpp"
#include "auto_qb/fuse/module.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/hr/module.hpp"
#include "auto_qb/hr/runtime.hpp"
#include "auto_qb/maintenance/module.hpp"
#include "auto_qb/maintenance/pump.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/platform/logging.hpp"
#include "auto_qb/platform/tray.hpp"
#include "auto_qb/platform/tray_app_controller.hpp"
#include "auto_qb/platform/yaml.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/speed_policy/module.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/transfer/module.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/tracker/module.hpp"
#include "auto_qb/traffic_monitor/module.hpp"
#include "auto_qb/tvshows/parser.hpp"
#include "auto_qb/version.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/write_actions/write_actions.hpp"
#include "qb_ops_port.hpp"
#include "recording_writes.hpp"
#include "open_path_port.hpp"
#include "skip_bulk_tracker.hpp"
#include "claim_launcher_port.hpp"
#include "traffic_agent_port.hpp"
#include "rule_ports.hpp"
#include "traffic_history_curves.hpp"
#include "traffic_source_refresh.hpp"
#include "traffic_subscription_pump.hpp"
#include "web_routes.hpp"
#include "web_tool_bridge.hpp"

namespace auto_qb::app {

namespace {

bool has_version_flag(int argc, char** argv) {
    for (int i = 1; i < argc; ++i) {
        if (std::string(argv[i]) == "--version") return true;
        if (std::string(argv[i]) == "-v") return true;
    }
    return false;
}

bool is_loopback_host(std::string host) {
    const auto scheme_pos = host.find("://");
    if (scheme_pos != std::string::npos) host = host.substr(scheme_pos + 3);
    if (!host.empty() && host.front() == '[') {
        const auto close = host.find(']');
        if (close != std::string::npos) host = host.substr(1, close - 1);
    }
    std::transform(host.begin(), host.end(), host.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return host == "localhost" || host == "127.0.0.1" || host == "::1";
}

void warn_insecure_remote_http(const contracts::QbConfigView& qb) {
    if (qb.base_url.rfind("http://", 0) != 0 || is_loopback_host(qb.host)) return;
    platform::log_warn("安全警告: qBittorrent 配置为非回环明文 HTTP(" + qb.base_url +
                       ")，登录凭据/Cookie 与种子元数据可能被嗅探或篡改；请将 qbittorrent.host 写为 "
                       "https://<host> 启用 HTTPS 与证书校验，或仅连接本机/受信内网");
}

contracts::WebJson transfer_summary_json(
    const transfer::TransferBatchSummary& summary) {
    return {
        {"total", summary.total},
        {"success", summary.success},
        {"skipped", summary.skipped},
        {"failed", summary.failed},
        {"dry_run", summary.dry_run},
        {"source_deleted", summary.source_deleted},
        {"source_delete_failed", summary.source_delete_failed}};
}

}  // namespace

contracts::HttpResponse make_json_http_response(
    int status, contracts::WebJson body) {
    contracts::HttpResponse response;
    response.status = status;
    response.content_type = "application/json; charset=utf-8";
    response.body = std::move(body).dump();
    return response;
}

bool transfer_batch_has_data(
    const transfer::TransferBatchResult& batch) {
    return batch.status != "idle" || !batch.results.empty();
}

contracts::WebJson transfer_batch_json(
    const transfer::TransferBatchResult& batch) {
    contracts::WebJson json;
    json["status"] = batch.status;
    json["error"] = batch.error;
    json["target_name"] = batch.target_name;
    json["dry_run"] = batch.dry_run;
    json["state_saved"] = batch.state_saved;
    json["summary"] = transfer_summary_json(batch.summary);

    contracts::WebJson results = contracts::WebJson::array();
    for (const auto& result : batch.results) {
        results.push_back({
            {"hash", result.hash},
            {"source_hash", result.source_hash},
            {"target", result.target_name},
            {"status", result.status},
            {"code", result.code},
            {"reason", result.reason},
            {"phase", result.phase},
            {"verified", result.verified},
            {"target_paused", result.target_paused},
            {"source_deleted", result.source_deleted},
            {"dry_run", result.dry_run},
            {"attempts", result.attempts}});
    }
    json["results"] = std::move(results);
    return json;
}

contracts::WebJson transfer_progress_json(
    const transfer::TransferBatchResult& batch) {
    contracts::WebJson progress;
    progress["status"] = batch.status;
    progress["target_name"] = batch.target_name;
    progress["total"] = batch.summary.total;
    progress["success"] = batch.summary.success;
    progress["failed"] = batch.summary.failed;
    progress["skipped"] = batch.summary.skipped;
    progress["dry_run"] = batch.summary.dry_run;
    progress["processed"] = batch.summary.success + batch.summary.failed +
                            batch.summary.skipped + batch.summary.dry_run;
    progress["state_saved"] = batch.state_saved;
    return progress;
}

contracts::WebJson transfer_state_body(
    contracts::WebJson state,
    const transfer::TransferBatchResult& batch) {
    const bool has_batch = transfer_batch_has_data(batch);
    state["status"] = has_batch ? batch.status : "idle";
    state["last_batch"] =
        has_batch ? transfer_batch_json(batch) : nullptr;
    state["progress"] =
        has_batch ? transfer_progress_json(batch) : nullptr;
    state["summary"] = transfer_summary_json(batch.summary);
    state["batches"] = contracts::WebJson::array();
    if (has_batch) {
        state["batches"].push_back(transfer_batch_json(batch));
    }
    state["data_source"] = "transfer_domain_snapshot";
    return state;
}

contracts::WebJson transfer_batches_body(
    const transfer::TransferBatchResult& batch) {
    const bool has_batch = transfer_batch_has_data(batch);
    contracts::WebJson body;
    body["status"] = has_batch ? batch.status : "idle";
    body["batches"] = contracts::WebJson::array();
    body["last_batch"] =
        has_batch ? transfer_batch_json(batch) : nullptr;
    body["progress"] =
        has_batch ? transfer_progress_json(batch) : nullptr;
    body["summary"] = transfer_summary_json(batch.summary);
    if (has_batch) {
        body["batches"].push_back(transfer_batch_json(batch));
    }
    body["data_source"] = "transfer_last_batch_only";
    return body;
}

contracts::WebJson traffic_history_json(
    const contracts::TrafficSnapshotView* snapshot) {
    contracts::WebJson body;
    body["state"] = snapshot ? snapshot->state : "off";
    body["date"] = snapshot ? snapshot->date : "";
    body["history"] = contracts::WebJson::array();
    body["caliber"] = "wan";
    body["series"] = contracts::WebJson::array();
    if (snapshot) {
        for (const auto& row : snapshot->history) {
            body["history"].push_back({
                {"date", row.date},
                {"up", row.up},
                {"down", row.down}});
        }
        body["data_source"] = "traffic_monitor_snapshot";
        if (snapshot->caliber.has_value() && snapshot->caliber->is_object()) {
            const auto& bundle = *snapshot->caliber;
            if (bundle.contains("caliber") && bundle["caliber"].is_string()) {
                body["caliber"] = bundle["caliber"].get<std::string>();
            }
            if (bundle.contains("series") && bundle["series"].is_array()) {
                body["series"] = bundle["series"];
            }
        }
    } else {
        body["data_source"] = "traffic_history_unavailable";
    }
    return body;
}

contracts::HttpResponse traffic_history_response(
    std::function<std::optional<contracts::TrafficSnapshotView>()> read) {
    try {
        const auto snapshot = read ? read() : std::nullopt;
        return make_json_http_response(
            200, traffic_history_json(snapshot ? &*snapshot : nullptr));
    } catch (const std::exception& error) {
        platform::log_error(
            std::string("traffic history snapshot read failed: ") +
            contracts::ErrorEventRing::sanitize(error.what()));
        contracts::WebJson body;
        body["ok"] = false;
        body["error"] = "traffic history snapshot is temporarily unavailable";
        body["code"] = "traffic_history_read_failed";
        return make_json_http_response(500, std::move(body));
    }
}

namespace {

std::string redact_url_credentials(const std::string& value) {
    const auto scheme = value.find("://");
    if (scheme == std::string::npos) return value;
    const auto authority_start = scheme + 3;
    const auto authority_end = value.find_first_of("/?#", authority_start);
    const std::size_t end =
        authority_end == std::string::npos ? value.size() : authority_end;
    const auto at = value.rfind('@', end);
    if (at == std::string::npos || at <= authority_start) return value;

    const std::string host_and_rest = value.substr(at + 1);
    return value.substr(0, scheme + 3) + "***@" + host_and_rest;
}

}  // namespace

// Schema-sensitive fields (qbittorrent.password/api_key, web.token, transfer
// target credentials) plus common credential naming.  Normalize '-'/' '/case
// so api-key / private-key / clientKey / access-key are all caught.
bool is_sensitive_config_key(const std::string& raw_key) {
    std::string key;
    key.reserve(raw_key.size());
    for (unsigned char c : raw_key) {
        if (c == '-' || c == ' ') key.push_back('_');
        else key.push_back(static_cast<char>(std::tolower(c)));
    }
    static const std::vector<std::string> parts = {
        "password", "passwd", "passkey", "token", "secret", "cookie", "authkey",
        "authorization", "api_key", "apikey", "webhook", "private_key",
        "access_key", "client_key", "credential", "auth_code", "auth",
        "session", "sign", "signature", "key"};
    for (const auto& p : parts) if (key.find(p) != std::string::npos) return true;
    return false;
}

void mask_sensitive_config(contracts::WebJson& node) {
    if (node.is_object()) {
        for (auto it = node.begin(); it != node.end(); ++it) {
            if (it->is_string()) {
                const std::string value = it->get<std::string>();
                if (!value.empty() && is_sensitive_config_key(it.key())) {
                    *it = "********";
                } else if (value.find("://") != std::string::npos &&
                           value.find('@') != std::string::npos) {
                    *it = redact_url_credentials(value);
                } else {
                    mask_sensitive_config(*it);
                }
            } else {
                mask_sensitive_config(*it);
            }
        }
    } else if (node.is_array()) {
        for (auto& item : node) mask_sensitive_config(item);
    }
}

namespace {

bool is_non_empty_string(const contracts::WebJson& value) {
    if (!value.is_string()) return false;
    const std::string text = value.get<std::string>();
    return text.find_first_not_of(" \t\r\n") != std::string::npos;
}

// state_file derivation is reached only after validation.  A whitespace-only
// value is therefore an explicit invalid path and has already failed before
// this trimmed "has a usable path" predicate can suppress derivation.

bool has_explicit_state_file(const contracts::WebJson& config) {
    return config.is_object() && config.contains("state_file") &&
           is_non_empty_string(config.at("state_file"));
}

constexpr int kConfigSchemaVersion = 8;

void stamp_config_schema_version(contracts::WebJson& document) {
    if (document.is_object() && document.contains("config") &&
        document.at("config").is_object()) {
        document["config"]["schema_version"] = kConfigSchemaVersion;
    }
}

class LedgerSpeedCurveSlice final : public speed_policy::SpeedCurveStateSlice {
public:
    explicit LedgerSpeedCurveSlice(state_ledger::StateLedger& ledger) : ledger_(ledger) {}

    speed_policy::SpeedCurveState get() const override {
        const auto& data = ledger_.data();
        if (!data.contains("speed_limit_curve") || !data.at("speed_limit_curve").is_object()) {
            return {};
        }
        return speed_policy::parse_speed_curve_state(
            data.at("speed_limit_curve").dump());
    }

    void set(const speed_policy::SpeedCurveState& value) override {
        ledger_.data()["speed_limit_curve"] =
            nlohmann::ordered_json::parse(speed_policy::serialize_speed_curve_state(value));
    }

    bool save(const speed_policy::SpeedCurveState& value, std::string* error) override {
        try {
            set(value);
            if (error) error->clear();
            return true;
        } catch (const std::exception& e) {
            if (error) *error = e.what();
            return false;
        }
    }

private:
    state_ledger::StateLedger& ledger_;
};

class LedgerFuseStateSlice final : public fuse::FuseStateSlice {
public:
    explicit LedgerFuseStateSlice(state_ledger::StateLedger& ledger) : ledger_(ledger) {}

    fuse::FuseState get() const override {
        const auto& data = ledger_.data();
        if (!data.contains(fuse::kStateKey) || !data.at(fuse::kStateKey).is_object()) {
            return {};
        }
        return fuse::parse_fuse_state(data.at(fuse::kStateKey).dump());
    }

    void set(const fuse::FuseState& value) override {
        ledger_.data()[fuse::kStateKey] =
            nlohmann::ordered_json::parse(fuse::serialize_fuse_state(value));
    }

    bool save(const fuse::FuseState& value, std::string* error) override {
        const bool had_previous = ledger_.data().contains(fuse::kStateKey);
        nlohmann::ordered_json previous;
        if (had_previous) previous = ledger_.data().at(fuse::kStateKey);
        try {
            set(value);
            ledger_.save();
            if (error) error->clear();
            return true;
        } catch (const std::exception& e) {
            if (had_previous) {
                ledger_.data()[fuse::kStateKey] = std::move(previous);
            } else {
                ledger_.data().erase(fuse::kStateKey);
            }
            if (error) *error = e.what();
            return false;
        }
    }

private:
    state_ledger::StateLedger& ledger_;
};

class LedgerTransferStateSlice final : public transfer::TransferStateSlice {
public:
    explicit LedgerTransferStateSlice(state_ledger::StateLedger& ledger) : ledger_(ledger) {}

    transfer::TransferState get() const override {
        const auto& data = ledger_.data();
        if (!data.contains(transfer::kStateKey) || !data.at(transfer::kStateKey).is_object()) {
            return {};
        }
        return transfer::parse_transfer_state(data.at(transfer::kStateKey).dump());
    }

    void set(const transfer::TransferState& value) override {
        ledger_.data()[transfer::kStateKey] =
            nlohmann::ordered_json::parse(transfer::serialize_transfer_state(value));
    }

    bool save(const transfer::TransferState& value, std::string* error) override {
        const bool had_previous = ledger_.data().contains(transfer::kStateKey);
        nlohmann::ordered_json previous;
        if (had_previous) previous = ledger_.data().at(transfer::kStateKey);
        try {
            set(value);
            ledger_.save();
            if (error) error->clear();
            return true;
        } catch (const std::exception& e) {
            if (had_previous) {
                ledger_.data()[transfer::kStateKey] = std::move(previous);
            } else {
                ledger_.data().erase(transfer::kStateKey);
            }
            if (error) *error = e.what();
            return false;
        }
    }

private:
    state_ledger::StateLedger& ledger_;
};

class LedgerOpsStateSlice final : public ops::OpsStateSlice {
public:
    explicit LedgerOpsStateSlice(state_ledger::StateLedger& ledger) : ledger_(ledger) {}

    ops::OpsState get() const override {
        const auto& data = ledger_.data();
        if (!data.contains(kStateKey) || !data.at(kStateKey).is_object()) return {};
        return ops::parse_ops_state(data.at(kStateKey).dump());
    }

    void set(const ops::OpsState& value) override {
        ledger_.data()[kStateKey] =
            nlohmann::ordered_json::parse(ops::serialize_ops_state(value));
    }

    bool save(const ops::OpsState& value, std::string* error) override {
        const bool had_previous = ledger_.data().contains(kStateKey);
        nlohmann::ordered_json previous;
        if (had_previous) previous = ledger_.data().at(kStateKey);
        try {
            set(value);
            ledger_.save();
            if (error) error->clear();
            return true;
        } catch (const std::exception& e) {
            if (had_previous) {
                ledger_.data()[kStateKey] = std::move(previous);
            } else {
                ledger_.data().erase(kStateKey);
            }
            if (error) *error = e.what();
            return false;
        }
    }

private:
    static constexpr const char* kStateKey = "ops_state";
    state_ledger::StateLedger& ledger_;
};

class LedgerRelocateStateSlice final : public relocate::RelocateStateSlice {
public:
    explicit LedgerRelocateStateSlice(state_ledger::StateLedger& ledger) : ledger_(ledger) {}

    relocate::RelocateState get() const override {
        const auto& data = ledger_.data();
        if (!data.contains(relocate::kStateKey) || !data.at(relocate::kStateKey).is_object()) return {};
        return relocate::parse_relocate_state(data.at(relocate::kStateKey).dump());
    }

    void set(const relocate::RelocateState& value) override {
        ledger_.data()[relocate::kStateKey] =
            nlohmann::ordered_json::parse(relocate::serialize_relocate_state(value));
    }

    bool save(const relocate::RelocateState& value, std::string* error) override {
        const bool had_previous = ledger_.data().contains(relocate::kStateKey);
        nlohmann::ordered_json previous;
        if (had_previous) previous = ledger_.data().at(relocate::kStateKey);
        try {
            set(value);
            ledger_.save();
            if (error) error->clear();
            return true;
        } catch (const std::exception& e) {
            if (had_previous) {
                ledger_.data()[relocate::kStateKey] = std::move(previous);
            } else {
                ledger_.data().erase(relocate::kStateKey);
            }
            if (error) *error = e.what();
            return false;
        }
    }

private:
    state_ledger::StateLedger& ledger_;
};

class UnsupportedTransferTargetAdapter final : public transfer::TransferDownloaderPort {
public:
    explicit UnsupportedTransferTargetAdapter(std::string type) : type_(std::move(type)) {}

    std::string type() const override { return type_; }
    std::vector<std::string> capabilities() const override { return {}; }
    std::string test_connection() override {
        throw transfer::TransferAdapterError(
            "该下载器类型的传输适配器尚未实现: " + type_);
    }
    transfer::TransferAddResult add_torrent(
        const transfer::TransferAddRequest&) override {
        return transfer::TransferAddResult::failed(
            "该下载器类型的传输适配器尚未实现: " + type_);
    }
    std::optional<transfer::TransferTargetTorrent> find_torrent(
        const std::string&) override {
        return std::nullopt;
    }
    bool pause_torrent(const std::string&) override { return false; }

private:
    std::string type_;
};

class QbTransferTargetAdapter final : public transfer::TransferDownloaderPort {
public:
    explicit QbTransferTargetAdapter(contracts::TransferTargetView config)
        : config_(std::move(config)), client_(make_qb_config(config_)) {}

    std::string type() const override { return "qb"; }

    std::vector<std::string> capabilities() const override {
        return transfer::field_keys();
    }

    std::string test_connection() override {
        client_.authenticate();
        return client_.webapi_version();
    }

    transfer::TransferAddResult add_torrent(const transfer::TransferAddRequest& request) override {
        transfer::TransferAddResult result;
        if (request.torrent_bytes.empty()) {
            result.status = transfer::TransferAddStatus::Failed;
            result.reason = "种子导出内容为空";
            return result;
        }

        std::map<std::string, std::string> wire_fields;
        std::vector<std::string> ignored;
        const auto supported = capabilities();
        for (const auto& [key, value] : request.fields) {
            if (std::find(supported.begin(), supported.end(), key) == supported.end()) {
                ignored.push_back(key);
                continue;
            }
            std::string wire_key = key;
            if (key == "share_ratio_limit") wire_key = "ratio_limit";
            if (key == "up_limit") wire_key = "upload_limit";
            if (key == "down_limit") wire_key = "download_limit";
            if (key == "seeding_time_limit") wire_key = "seeding_time";
            if (key != "super_seeding") wire_fields[wire_key] = value;
        }
        result.ignored_fields = std::move(ignored);

        try {
            client_.add_torrent_file(request.torrent_bytes, wire_fields, request.skip_check);
            result.status = transfer::TransferAddStatus::Added;
            result.reason = "目标 qB 已受理添加请求";
            result.infohash = request.probe_hash;
            if (request.fields.count("super_seeding") &&
                request.fields.at("super_seeding") == "true" && !request.probe_hash.empty()) {
                try {
                    client_.set_super_seeding({request.probe_hash}, true);
                } catch (const std::exception& e) {
                    result.reason += std::string("; 超级做种设置失败: ") + e.what();
                }
            }
            return result;
        } catch (const contracts::HttpStatusError& e) {
            result.http_status = e.http_status();
            if (is_duplicate_error(e.what()) && !request.probe_hash.empty()) {
                auto existing = find_torrent(request.probe_hash);
                if (existing) {
                    result.status = transfer::TransferAddStatus::Skipped;
                    result.reason =
                        std::string("目标已存在相同 hash 的种子: ") + e.what();
                    result.infohash = existing->hash;
                    return result;
                }
            }
            result.status = transfer::TransferAddStatus::Failed;
            result.reason = e.what();
            return result;
        } catch (const std::exception& e) {
            const std::string message = e.what();
            if (is_duplicate_error(message) && !request.probe_hash.empty()) {
                auto existing = find_torrent(request.probe_hash);
                if (existing) {
                    result.status = transfer::TransferAddStatus::Skipped;
                    result.reason = "目标已存在相同 hash 的种子: " + message;
                    result.infohash = existing->hash;
                    return result;
                }
            }
            result.status = transfer::TransferAddStatus::Failed;
            result.reason = message;
            return result;
        }
    }

    std::optional<transfer::TransferTargetTorrent> find_torrent(const std::string& hash) override {
        try {
            const auto torrents = client_.torrents_info();
            const std::string wanted = to_lower(hash);
            for (const auto& torrent : torrents) {
                const std::string hash =
                    torrent.hash_v1.empty() ? torrent.id : torrent.hash_v1;
                if (to_lower(hash) == wanted ||
                    to_lower(torrent.hash_v2) == wanted) {
                    transfer::TransferTargetTorrent item;
                    item.hash = hash;
                    item.state = torrent.state;
                    return item;
                }
            }
        } catch (const std::exception&) {
            return std::nullopt;
        }
        return std::nullopt;
    }

    bool pause_torrent(const std::string& hash) override {
        try {
            client_.pause_torrents({hash});
            return true;
        } catch (const std::exception&) {
            return false;
        }
    }

private:
    static contracts::QbConfigView make_qb_config(const contracts::TransferTargetView& target) {
        contracts::QbConfigView config;
        config.base_url = target.base_url;
        config.username = target.username;
        config.password = target.password;
        config.api_key = target.api_key;
        const auto scheme = target.base_url.find("://");
        if (scheme != std::string::npos) {
            const auto authority_start = scheme + 3;
            const auto slash = target.base_url.find('/', authority_start);
            const auto authority = slash == std::string::npos
                                       ? target.base_url.substr(authority_start)
                                       : target.base_url.substr(authority_start, slash - authority_start);
            const auto colon = authority.find(':');
            config.host = colon == std::string::npos ? authority : authority.substr(0, colon);
            if (colon != std::string::npos) {
                try {
                    config.port = std::stoi(authority.substr(colon + 1));
                } catch (...) {
                    // Default port remains valid for scheme-only URLs.
                }
            }
        }
        return config;
    }

    static std::string to_lower(std::string value) {
        std::transform(value.begin(), value.end(), value.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        return value;
    }

    static bool is_duplicate_error(const std::string& message) {
        const std::string lowered = to_lower(message);
        return lowered.find("duplicate") != std::string::npos ||
               lowered.find("already exists") != std::string::npos ||
               lowered.find("conflict") != std::string::npos ||
               lowered.find("409") != std::string::npos ||
               message.find("已存在") != std::string::npos ||
               message.find("重复") != std::string::npos;
    }

    contracts::TransferTargetView config_;
    qb_client::QbClient client_;
};

int report_config_error(const config_runtime::ConfigLoadResult& result) {
    if (result.errors.size() == 1 && result.errors.front().rfind("配置", 0) == std::string::npos &&
        (result.errors.front().find("读取") != std::string::npos || result.errors.front().find("YAML") != std::string::npos ||
         result.errors.front().find("无法打开") != std::string::npos)) {
        std::cerr << "配置错误: " << result.errors.front() << "\n";
        return 1;
    }
    std::cerr << "配置错误: 配置校验失败(" << result.path << "), 共 " << result.errors.size() << " 处:\n";
    for (std::size_t i = 0; i < result.errors.size(); ++i) {
        std::cerr << "  [" << (i + 1) << "] " << result.errors[i] << "\n";
    }
    return 1;
}

// DOM projections of one store snapshot (defined after the row builders).
struct SnapshotProjection {
    contracts::WebJson groups;
    contracts::WebJson singles;
    contracts::WebJson torrents;
};
contracts::WebJson build_member_row(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::string* occ_key,
    const std::map<std::string, hr::HrSiteView>* views = nullptr,
    const TrackerHealth* health = nullptr,
    const contracts::WebJson* relocate = nullptr,
    bool site_provisional = false);
contracts::WebJson build_seed_row(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::string* occ_key,
    const std::map<std::string, hr::HrSiteView>* views = nullptr,
    const TrackerHealth* health = nullptr,
    const contracts::WebJson* relocate = nullptr,
    bool site_provisional = false);
SnapshotProjection project_snapshot(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::map<std::string, hr::HrSiteView>* views = nullptr,
    const std::function<TrackerHealth(const contracts::Torrent&)>* health_provider = nullptr,
    const std::function<contracts::WebJson(const contracts::Torrent&)>* relocate_provider = nullptr,
    bool site_provisional = false,
    grouping::GroupingModule* grouping = nullptr);
contracts::WebJson build_shows_view(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<ShowsFilesResult(const std::string& hash)>&
        files_for_hash = {},
    const std::map<std::string, hr::HrSiteView>* views = nullptr,
    std::vector<std::string>* pending_hashes = nullptr);

class AppWebReadModel final : public contracts::WebReadModelPort {
public:
    AppWebReadModel(std::string config_path,
                    std::shared_ptr<const contracts::ConfigView> config,
                    AppWebReadModelDeps deps)
        : config_path_(std::move(config_path)),
          config_(std::move(config)),
          deps_(std::move(deps)) {}

    std::int64_t state_revision() override {
        const std::int64_t base =
            deps_.state_revision
                ? deps_.state_revision()
                : (deps_.search_revision ? deps_.search_revision() : 0);
        return base + local_invalidation_.load(std::memory_order_relaxed);
    }

    void invalidate_state() override {
        local_invalidation_.fetch_add(1, std::memory_order_relaxed);
    }

    // One request, one store snapshot (review F4): the count, groups and
    // torrents of the DOM are derived from the same published snapshot that
    // is handed out with it, so the delta tracker's baseline and the rows the
    // direct writer serializes are the same generation.  DOM-only deps
    // publish no typed rows.
    contracts::WebStateView state_view() override {
        auto rows = pinned_rows();
        return {build_snapshot(rows.get(), true), std::move(rows)};
    }

    // Plan cpp-acceptance-perf B4 (batch 5): the non-state routes read the
    // typed rows and this lightweight snapshot, so the 49-field torrent DOM
    // rows are not built for them.  The light snapshot carries status,
    // groups, categories, tags, speed and server only (no torrents array).
    contracts::WebStateView state_light_view() override {
        auto rows = pinned_rows();
        return {build_snapshot(rows.get(), false), std::move(rows)};
    }

    contracts::WebJson state_snapshot() override {
        return build_snapshot(pinned_rows().get(), true);
    }

    contracts::WebJson public_config() override {
        contracts::WebJson response;
        response["web"]["skip_local_verify"] =
            config_ ? config_->web.skip_local_verify : false;
        return response;
    }

    contracts::WebJson config_tree() override {
        try {
            contracts::WebJson tree = platform::parse_yaml_file(config_path_);
            mask_sensitive_config(tree);
            return tree;
        } catch (const std::exception& error) {
            contracts::WebJson response;
            response["error"] = error.what();
            response["read_error"] = error.what();
            return response;
        }
    }

    contracts::WebJson system_info() override {
        contracts::WebJson info;
        info["version"] = kVersion;
        info["state_file"] = config_ ? config_->runtime->state_file : "";
        info["data_dir"] = config_ ? config_->runtime->data_dir : "";
        info["main_tick"] = config_ ? config_->runtime->main_tick : 0.0;
        return info;
    }

private:
    // One store snapshot per read; nullptr for DOM-only deps.
    std::shared_ptr<const contracts::Snapshot> pinned_rows() {
        return deps_.store_snapshot ? deps_.store_snapshot() : nullptr;
    }

    // With a pinned store snapshot the count, groups and torrents come from
    // it (the same generation as the rows handed to the direct writer);
    // DOM-only deps fall back to their function hooks.  include_torrent_rows
    // = false leaves the per-seed 49-field torrent DOM rows out (B4 light
    // snapshot): the non-state routes read the typed records instead.
    contracts::WebJson build_snapshot(const contracts::Snapshot* records,
                                      bool include_torrent_rows = true) {
        const std::size_t torrent_count =
            records ? records->size()
                    : (deps_.torrent_count ? deps_.torrent_count() : 0);
        const std::int64_t search_rev = state_revision();

        const std::vector<contracts::TrackerConfigView> empty_confs;
        const std::vector<contracts::TrackerConfigView>& confs =
            config_ ? config_->trackers : empty_confs;

        // 本快照的不可变站点判定视图(每站点只读一次); 空 hook = 无站点证据, 回退本地。
        auto hr_views = deps_.hr_site_views ? deps_.hr_site_views() : nullptr;
        const std::map<std::string, hr::HrSiteView>* views = hr_views.get();

        contracts::WebJson groups = contracts::WebJson::array();
        contracts::WebJson singles = contracts::WebJson::array();
        contracts::WebJson torrents = contracts::WebJson::array();
        if (records) {
            const bool provisional = deps_.site_provisional ? deps_.site_provisional() : false;
            const SnapshotProjection projection = project_snapshot(
                *records, confs, views,
                deps_.tracker_health ? &deps_.tracker_health : nullptr,
                deps_.relocate_annotation ? &deps_.relocate_annotation : nullptr,
                provisional, deps_.grouping);
            groups = projection.groups;
            singles = projection.singles;
            if (include_torrent_rows) torrents = projection.torrents;
        } else {
            groups = deps_.groups ? deps_.groups() : contracts::WebJson::array();
            if (include_torrent_rows) {
                torrents = deps_.torrents ? deps_.torrents()
                                          : contracts::WebJson::array();
            }
        }
        if (!groups.is_array()) groups = contracts::WebJson::array();
        if (!singles.is_array()) singles = contracts::WebJson::array();
        if (!torrents.is_array()) torrents = contracts::WebJson::array();

        // Shows ride the same generation snapshot as groups/singles/torrents.
        // state_light_view (include_torrent_rows=false) and DOM-only deps carry
        // no per-seed rows: publish the empty tree, no extra read-model hook.
        contracts::WebJson shows;
        if (records && include_torrent_rows) {
            shows = build_shows_view(*records, confs, deps_.files_for_hash, views);
        } else {
            shows = contracts::WebJson{
                {"list", contracts::WebJson::array()},
                {"unrecognized", contracts::WebJson::array()}};
        }

        // issue 1038 P1: totals 为全量种子下载/上传速度合计（对齐 Python speed_totals 口径）。
        // typed records 路径直接求和；DOM 兜底路径对 torrents 数组的 dlspeed/upspeed 字段
        // 求和，缺字段或非数值取 0。
        std::int64_t total_dlspeed = 0;
        std::int64_t total_upspeed = 0;
        if (records) {
            for (const contracts::Torrent& torrent : *records) {
                total_dlspeed += torrent.download_speed;
                total_upspeed += torrent.upload_speed;
            }
        } else {
            auto fallback_speed = [](const contracts::WebJson& torrent,
                                     const char* key) -> std::int64_t {
                const auto it = torrent.find(key);
                if (it == torrent.end() || !it->is_number()) return 0;
                if (it->is_number_integer()) return it->get<std::int64_t>();
                return static_cast<std::int64_t>(it->get<double>());
            };
            for (const contracts::WebJson& torrent : torrents) {
                if (!torrent.is_object()) continue;
                total_dlspeed += fallback_speed(torrent, "dlspeed");
                total_upspeed += fallback_speed(torrent, "upspeed");
            }
        }

        contracts::WebJson status;
        status["connected"] = true;
        // C++ 侧无全局暂停开关：paused 形状对齐 Python bool，语义恒 false。
        status["paused"] = false;
        status["torrents"] = static_cast<int>(torrent_count);
        status["groups"] = static_cast<int>(groups.size());
        status["version"] = kVersion;
        status["traffic"] =
            deps_.traffic_view ? deps_.traffic_view() : contracts::WebJson::object();
        status["search_rev"] = static_cast<long long>(search_rev);

        contracts::WebJson response;
        response["status"] = std::move(status);
        response["groups"] = std::move(groups);
        response["singles"] = std::move(singles);
        response["torrents"] = std::move(torrents);
        response["shows"] = std::move(shows);
        response["categories"] =
            deps_.category_definitions
                ? deps_.category_definitions()
                : contracts::WebJson::object();
        response["tags"] =
            deps_.tag_definitions ? deps_.tag_definitions()
                                  : contracts::WebJson::array();
        response["speed"] =
            deps_.speed_mode ? deps_.speed_mode() : nullptr;
        response["server"] =
            deps_.server_state ? deps_.server_state() : nullptr;
        contracts::WebJson totals;
        totals["dlspeed"] = total_dlspeed;
        totals["upspeed"] = total_upspeed;
        response["totals"] = std::move(totals);
        response["rid"] = static_cast<long long>(search_rev);
        response["state_version"] =
            static_cast<long long>(search_rev);
        return response;
    }

    std::atomic<std::int64_t> local_invalidation_{0};

    std::string config_path_;
    std::shared_ptr<const contracts::ConfigView> config_;
    AppWebReadModelDeps deps_;

    void set_config(
        std::shared_ptr<const contracts::ConfigView> config) override {
        config_ = std::move(config);
    }
};

namespace {

std::int64_t quantum_value(const std::string& field, std::int64_t value) {
    if (value < 0) return value;
    static const std::set<std::string> quantum_fields = {
        "seeding_time", "eta", "time_active", "last_activity"};
    if (quantum_fields.count(field)) return value / 60 * 60;
    return value;
}

bool is_virtual_tracker_url(const std::string& url) {
    return webui::is_virtual_tracker_url(url);
}

std::string derive_kind(const contracts::Torrent& torrent) {
    const std::string& s = torrent.state;
    if (s == "error" || s == "missingFiles") return "error";
    if (s.rfind("checking", 0) == 0) return "checking";
    if (s.rfind("moving", 0) == 0 || s == "allocating") return "moving";
    if (s.rfind("stopped", 0) == 0 || s.rfind("paused", 0) == 0) return "paused";
    if (s.rfind("downloading", 0) == 0 || s.rfind("stalledDL", 0) == 0 ||
        (s.size() >= 2 && s.compare(s.size() - 2, 2, "DL") == 0)) {
        return "downloading";
    }
    if (s.rfind("uploading", 0) == 0 || s.rfind("stalledUP", 0) == 0 ||
        (s.size() >= 2 && s.compare(s.size() - 2, 2, "UP") == 0)) {
        return "seeding";
    }
    return "other";
}

// qB TrackerStatus 错误状态集(对齐 Python _TRACKER_ERROR_STATUSES):
// 4=not working / 5=tracker error / 6=unreachable。
constexpr std::array<int, 3> kTrackerErrorStatuses = {4, 5, 6};
// site_alert_msg 截断长度(对齐 Python SITE_ALERT_MSG_MAX)。
constexpr std::size_t kSiteAlertMsgMax = 200;

// 仅按 ASCII 空白(空格/Tab/CR/LF)裁剪; Python str.strip 按 Unicode 空白集裁剪,
// 本实现未引入 Unicode 空白表, 非 ASCII 空白(NBSP/全角空格等)会残留——边界已知, 暂不扩。
std::string trim_tracker_msg(const std::string& msg) {
    const auto first = msg.find_first_not_of(" \t\r\n");
    if (first == std::string::npos) return "";
    const auto last = msg.find_last_not_of(" \t\r\n");
    return msg.substr(first, last - first + 1);
}

bool tracker_status_is_error(int status) {
    for (int code : kTrackerErrorStatuses) {
        if (status == code) return true;
    }
    return false;
}

// 从 tracker 条目列表提取首条非空错误状态 msg(对齐 Python _fetch_tracker_error):
// 虚拟条目(DHT/PeX/LSD)跳过; status 属错误集且 msg strip 非空即返回。取不到返回 ""。
std::string derive_tracker_error_msg(
    const std::vector<contracts::TrackerEntry>& entries) {
    for (const contracts::TrackerEntry& entry : entries) {
        if (is_virtual_tracker_url(entry.url)) continue;
        if (!tracker_status_is_error(entry.status)) continue;
        const std::string msg = trim_tracker_msg(entry.msg);
        if (!msg.empty()) return msg;
    }
    return "";
}

// 对齐 Python refresh_tracker_health 扫描桶: error 态(除 missingFiles) + 活跃态
// seeding/downloading/checking; paused/moving/other/missingFiles 不取数(暂停种子不汇报,
// 搬迁期间 tracker 不可达, 报错文本无意义)。请求侧门控: 桶外记录不触发 /trackers 拉取。
bool should_observe_tracker_health_impl(const contracts::Torrent& torrent) {
    if (torrent.state == "missingFiles") return false;
    const std::string kind = derive_kind(torrent);
    if (kind == "error") return true;
    return kind == "seeding" || kind == "downloading" || kind == "checking";
}

std::string derive_error_reason(const contracts::Torrent& torrent,
                                const TrackerHealth* health) {
    if (torrent.state == "missingFiles") return "文件丢失";
    // ERROR 态: 取预取/惰性解析出的 tracker 报错原文; 取不到(纯磁盘/IO 错误或
    // provider 缺位)回退固定文案「错误」, 与 Python `rec.tracker_error_msg or "错误"`
    // 的兜底分支一致。
    if (torrent.state == "error") {
        if (health && !health->error_msg.empty()) return health->error_msg;
        return "错误";
    }
    return "";
}

std::optional<contracts::TrackerConfigView> match_tracker_conf(
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::string& url) {
    if (url.empty() || is_virtual_tracker_url(url)) return std::nullopt;
    const auto matched = tracker::match_tracker_confs(confs, {url});
    if (matched.empty()) return std::nullopt;
    return matched.front();
}

// /api/search typed 行健康片段(B1): 与 build_member_row 同一口径派生 error_reason
// 与 site_alert 三元组; webui 模块只回写片段, 不复制第二套判定语义。
contracts::WebJson build_tracker_health_fragment(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const TrackerHealth* health) {
    contracts::WebJson fragment;
    fragment["error_reason"] = derive_error_reason(torrent, health);
    const auto matched = match_tracker_conf(confs, torrent.tracker);
    std::string alert;
    std::string alert_msg;
    if (is_virtual_tracker_url(torrent.tracker)) {
        // 纯 DHT/PeX/LSD/磁力无真实 tracker: 不算缺配置也不算报错, 空告警。
    } else if (!matched) {
        alert = "no_site_conf";
        alert_msg = "站点未在配置中";
    } else if (health && !health->health_msg.empty()) {
        alert = "tracker_error";
        alert_msg = health->health_msg.substr(0, kSiteAlertMsgMax);
    }
    fragment["site_alert"] = alert;
    fragment["site_alert_msg"] = alert_msg;
    return fragment;
}

// B3 relocate 成员标注片段: 把 C++ RelocateJob 已有字段投影到 Python member_relocate 形状。
// 未实现字段(alias_kind/alias_count/origin/armed_at/resume_*/finalize/foreign 账)诚实落
// 空串/0/空数组/false; foreign 通知账与完整 Job 字段属 Phase C, 不在本片。
std::string relocate_display_state(relocate::RelocateJobPhase phase) {
    switch (phase) {
    case relocate::RelocateJobPhase::Completed: return "done";
    case relocate::RelocateJobPhase::Failed: return "failed";
    case relocate::RelocateJobPhase::Cancelled: return "cancelled";
    case relocate::RelocateJobPhase::Pending:
    case relocate::RelocateJobPhase::Moving: return "moving";
    }
    return "moving";
}

std::string relocate_phase_token(relocate::RelocateJobPhase phase) {
    switch (phase) {
    case relocate::RelocateJobPhase::Pending: return "pending";
    case relocate::RelocateJobPhase::Moving: return "moving";
    case relocate::RelocateJobPhase::Completed: return "completed";
    case relocate::RelocateJobPhase::Failed: return "failed";
    case relocate::RelocateJobPhase::Cancelled: return "cancelled";
    }
    return "pending";
}

contracts::WebJson build_relocate_fragment(
    const relocate::RelocateJob& job, const std::string& torrent_hash) {
    contracts::WebJson fragment = contracts::WebJson::object();
    fragment["state"] = relocate_display_state(job.phase);
    fragment["phase"] = relocate_phase_token(job.phase);
    fragment["job_id"] = job.job_id;
    fragment["mover"] = job.mover == torrent_hash;
    fragment["src"] = job.source;
    fragment["dst"] = job.target;
    fragment["alias_kind"] = "";
    // alias_count 对齐 Python views_relocate: 别名链接位数量 = job.alias_paths 长度,
    // 不从常量造; alias_kind/origin/resume_*/armed_at/finalize 本片仍无 job 字段, 留诚实缺省。
    fragment["alias_count"] = static_cast<int>(job.alias_paths.size());
    fragment["created_at"] = job.created_at;
    fragment["armed_at"] = 0.0;
    fragment["updated_at"] = job.updated_at;
    // origin 本片未实现, 对齐 Python views_relocate.py:110 `job.get("origin") or "unknown"`。
    fragment["origin"] = "unknown";
    fragment["reason"] = job.last_error;
    fragment["resume_pending_count"] = 0;
    fragment["resume_pending_hashes"] = contracts::WebJson::array();
    fragment["resume_retries"] = 0;
    fragment["resume_exhausted"] = false;
    fragment["finalize"] = "";
    return fragment;
}

// R6b foreign 通知态标注片段: 对齐 Python views_relocate.foreign_member(:186-209) 字段
// 契约。通知态专属位: first_seen(账面首见, 同时占 updated_at 槽)、expired(location 置空
// = 映射已过期)、kind 透传(B/mismatch); 其余与 member_relocate 同形缺省。
contracts::WebJson build_relocate_foreign_fragment(
    const relocate::ForeignNotifiedEntry& entry) {
    contracts::WebJson fragment = contracts::WebJson::object();
    const std::string location = entry.location;
    fragment["state"] = "foreign";
    fragment["phase"] = entry.phase;
    fragment["job_id"] = entry.job_id;
    fragment["mover"] = false;
    fragment["src"] = entry.root;
    fragment["dst"] = location;
    fragment["alias_kind"] = "";
    fragment["alias_count"] = 0;
    fragment["created_at"] = 0.0;
    fragment["armed_at"] = 0.0;
    fragment["updated_at"] = entry.first_seen;
    fragment["origin"] = "";
    fragment["reason"] = "";
    fragment["resume_pending_count"] = 0;
    fragment["resume_pending_hashes"] = contracts::WebJson::array();
    fragment["resume_retries"] = 0;
    fragment["resume_exhausted"] = false;
    fragment["finalize"] = "";
    fragment["first_seen"] = entry.first_seen;
    fragment["expired"] = location.empty();
    fragment["kind"] = entry.kind;
    return fragment;
}

// 模板变量替换(对齐 Python infra/utils_paths.replace_vars): 当前仅支持
// ${required_seeding_time} → hr.required_seeding_time_raw; 无 HR 配置时留原文。
std::string replace_vars(const std::string& text, const contracts::HrRuleView* hr) {
    if (!hr) return text;
    static const std::string token = "${required_seeding_time}";
    std::string out = text;
    std::size_t pos = 0;
    while ((pos = out.find(token, pos)) != std::string::npos) {
        out.replace(pos, token.size(), hr->required_seeding_time_raw);
        pos += hr->required_seeding_time_raw.size();
    }
    return out;
}

// 本实例下载锚点(对齐 record.hr_anchor): 供站点判定作废「放行但本机重下」记录。
hr::HrAnchor make_hr_anchor(const contracts::Torrent& torrent) {
    hr::HrAnchor anchor;
    anchor.added_on = torrent.added_on;
    anchor.downloaded = torrent.downloaded;
    anchor.completion_on = torrent.completion_on;
    anchor.progress = torrent.progress;
    anchor.seeding_time = torrent.seeding_time;
    anchor.name = torrent.name;
    return anchor;
}

// 本地 HR 判定(对齐 Python record.py: _local_hr_triggered / _local_satisfied /
// hr_excluded / hr_excluded_by)。排除优先: 命中排除表则触发/达标恒 false, 与 Python
// _hr_guard 一致。本地达标基线在 evaluate_member_hr 里再按站点结论校正。
HrMemberVerdict evaluate_local_hr(
    const contracts::TrackerConfigView* conf, const contracts::Torrent& torrent) {
    HrMemberVerdict out;
    if (conf == nullptr || !conf->hr.present) return out;
    const auto& hr = conf->hr;
    out.has_rule = true;
    // 排除成员也回填配置基线(Python hr_view_fields 对排除记录无条件回填
    // required_total_seeding_time / required_share_ratio), 与触发/达标解耦。
    out.req_total_time = hr.required_total_seeding_time();
    out.req_ratio = hr.required_share_ratio;

    bool tag_hit = false;
    for (const std::string& tag : torrent.tags) {
        if (maintenance::match_tag_patterns(tag, hr.exclude_tags)) {
            tag_hit = true;
            break;
        }
    }
    const bool cat_hit =
        maintenance::match_tag_patterns(torrent.category, hr.exclude_categories);
    out.excluded = tag_hit || cat_hit;
    if (out.excluded) {
        out.excluded_by = tag_hit && cat_hit ? "tag+category" : tag_hit ? "tag" : "category";
        return out;
    }

    // 本地触发: 比例/下载量达线; 都不匹配(未知 condition)时以整份下完兜底。
    // 分母用 total_size —— 对齐 Python record.total_size(快照字段), 而非 size。
    const std::int64_t total = torrent.total_size;
    if (hr.condition_type == "dlratio") {
        if (total > 0 && torrent.downloaded >= 0 &&
            torrent.downloaded / static_cast<double>(total) >= hr.condition_value) {
            out.triggered = true;
        }
    } else if (hr.condition_type == "dlsize") {
        if (static_cast<double>(torrent.downloaded) >= hr.condition_value) {
            out.triggered = true;
        }
    }
    if (!out.triggered && total > 0 && torrent.downloaded >= total) out.triggered = true;

    // 本地达标基线: 做种时长 >= req+extra, 或分享率达标(ratio 通道; ratio>0 才要求)。
    const bool seeding_ok = torrent.seeding_time >= hr.required_total_seeding_time();
    const bool ratio_ok =
        hr.required_share_ratio > 0.0 && torrent.ratio >= hr.required_share_ratio;
    out.satisfied = seeding_ok || ratio_ok;
    return out;
}

// Site label for a torrent tracker URL, shared with build_member_row so the
// shows `sites` bucket and member rows cannot drift: matched conf uses
// tags[0] when present, else conf name; unmatched / virtual tracker -> "Unknown".
std::string tracker_site_label(
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::string& url) {
    const auto matched = match_tracker_conf(confs, url);
    if (!matched) return "Unknown";
    return !matched->tags.empty() ? matched->tags.front() : matched->name;
}

// Shows episode-node state rank, mirroring views_common._SHOW_STATE_RANK; unknown
// kinds fall back to the last rank (9).
int shows_state_rank(const std::string& kind) {
    static const std::map<std::string, int> rank = {
        {"error", 0}, {"downloading", 1}, {"checking", 2}, {"seeding", 3},
        {"paused", 4}, {"moving", 5},     {"other", 6}};
    const auto it = rank.find(kind);
    return it == rank.end() ? 9 : it->second;
}

double round_n(double value, int digits) {
    const double scale = std::pow(10.0, digits);
    return std::round(value * scale) / scale;
}

// 行对外 hash 表达式(与成员行 `hash` 字段同源): v1 优先, 缺省落 v2。
// Python 记录主键即 hash; C++ 记录主键 `id`(maindata map key)在 v2-only 等边界
// 可能与行 hash 不同, 对外投影(members/singles)一律用本表达式, 内部 store 查找仍按 id。
// 行 hash 对外口径: v1 优先, 缺省落 v2; v1/v2 双空时回落空串(真实 qB 记录不会双空,
// 边界现状保留——空串仅作测试/异常记录兜底, 不据此做成员索引)。
const std::string& torrent_row_hash(const contracts::Torrent& torrent) {
    return torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1;
}

grouping::GroupKey record_group_key(const contracts::Torrent& torrent) {
    using grouping::GroupingModule;
    grouping::GroupKey key;
    key.save_path = GroupingModule::path_normalize(torrent.save_path);
    const std::string prefix =
        key.save_path.empty() || key.save_path.back() == '/'
            ? key.save_path
            : key.save_path + "/";
    std::set<std::string> rels;
    for (const std::string& p : {torrent.content_path, torrent.root_path}) {
        const std::string np = GroupingModule::path_normalize(p);
        if (np.size() > prefix.size() &&
            np.compare(0, prefix.size(), prefix) == 0) {
            rels.insert(np.substr(prefix.size()));
        }
    }
    if (!torrent.name.empty()) {
        rels.insert(GroupingModule::path_normalize(torrent.name));
    }
    key.files.assign(rels.begin(), rels.end());
    return key;
}

}  // namespace

contracts::WebJson build_member_row(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::string* occ_key,
    const std::map<std::string, hr::HrSiteView>* views,
    const TrackerHealth* health,
    const contracts::WebJson* relocate,
    bool site_provisional) {
    contracts::WebJson item;
    const std::string hash = torrent_row_hash(torrent);

    const auto matched = match_tracker_conf(confs, torrent.tracker);
    std::string site = tracker_site_label(confs, torrent.tracker);
    std::string alert;
    std::string alert_msg;
    // 优先级对齐 Python _site_alert: no_site_conf > tracker_error。配置缺失时
    // 连报错文本都不可信, 故优先; tracker_error 文案截断 kSiteAlertMsgMax。
    if (!matched && !is_virtual_tracker_url(torrent.tracker)) {
        alert = "no_site_conf";
        alert_msg = "站点未在配置中";
    } else if (health && !health->health_msg.empty()) {
        alert = "tracker_error";
        alert_msg = health->health_msg.substr(0, kSiteAlertMsgMax);
    }

    item["hash"] = hash;
    item["name"] = torrent.name;
    item["site"] = site;
    item["state"] = torrent.state;
    item["kind"] = derive_kind(torrent);
    item["error_reason"] = derive_error_reason(torrent, health);
    item["site_alert"] = alert;
    item["site_alert_msg"] = alert_msg;
    item["site_provisional"] = site_provisional;
    item["dlspeed"] = torrent.download_speed;
    item["upspeed"] = torrent.upload_speed;
    item["uploaded"] = torrent.uploaded;
    item["size"] = torrent.size;
    item["save_path"] = torrent.save_path;
    // relocate 标注: 由 project_snapshot 的 relocate_provider 派生; 无 job/无 provider/
    // 闸关/类别不呈现落 null。foreign 通知账已由 provider 投影(kind B/mismatch);
    // 完整 Job 扩展字段(alias/origin/resume 等)尚未实现, 缺省诚实 null/0/[]/false。
    item["relocate"] = relocate ? *relocate : contracts::WebJson(nullptr);

    contracts::WebJson tags = contracts::WebJson::array();
    for (const std::string& tag : torrent.tags) tags.push_back(tag);
    item["tags"] = std::move(tags);

    item["category"] = torrent.category;
    item["progress"] = round_n(torrent.progress, 4);
    item["seeding_time"] = quantum_value("seeding_time", torrent.seeding_time);
    item["ratio"] = round_n(torrent.ratio, 3);
    item["added_on"] = torrent.added_on;
    item["eta"] = quantum_value("eta", torrent.eta);
    item["downloaded"] = torrent.downloaded;
    item["amount_left"] = torrent.amount_left;
    item["last_activity"] = quantum_value("last_activity", torrent.last_activity);
    item["time_active"] = quantum_value("time_active", torrent.time_active);
    item["completion_on"] = torrent.completion_on;
    item["availability"] = round_n(torrent.availability, 2);
    item["dl_limit"] = torrent.dl_limit;
    item["up_limit"] = torrent.up_limit;
    item["tracker"] = torrent.tracker;
    item["infohash_v1"] = torrent.hash_v1;
    item["infohash_v2"] = torrent.hash_v2;
    item["seen_complete"] = torrent.seen_complete;

    // HR 21 字段: 本地判定 + 站点侧 hr_check 判定链, 站点证据缺席时回退本地口径。
    const HrMemberVerdict hr = evaluate_member_hr(torrent, confs, views);
    project_hr_fields(item, hr);

    item["num_seeds"] = torrent.num_seeds;
    item["num_leechs"] = torrent.num_leechs;
    item["num_complete"] = torrent.num_complete;
    item["num_incomplete"] = torrent.num_incomplete;
    item["occ_key"] = occ_key ? contracts::WebJson(*occ_key)
                              : contracts::WebJson(nullptr);
    return item;
}

contracts::WebJson build_seed_row(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::string* occ_key,
    const std::map<std::string, hr::HrSiteView>* views,
    const TrackerHealth* health,
    const contracts::WebJson* relocate,
    bool site_provisional) {
    contracts::WebJson item = build_member_row(torrent, confs, occ_key, views, health, relocate,
                                               site_provisional);
    item["total_size"] = torrent.total_size;
    item["max_ratio"] = torrent.max_ratio;
    item["max_seeding_time"] = torrent.max_seeding_time;
    item["max_inactive_seeding_time"] = torrent.max_inactive_seeding_time;
    item["trackers_count"] = torrent.trackers_count;
    item["seq_dl"] = torrent.seq_dl;
    item["f_l_piece_prio"] = torrent.f_l_piece_prio;
    item["auto_tmm"] = torrent.auto_tmm;
    item["force_start"] = torrent.force_start;
    item["super_seeding"] = torrent.super_seeding;
    item["priority"] = torrent.priority;
    item["private"] = torrent.is_private;
    item["comment"] = torrent.comment;
    item["created_by"] = torrent.created_by;
    item["creation_date"] = torrent.creation_date;
    item["has_metadata"] = torrent.has_metadata;
    item["piece_size"] = torrent.piece_size;
    item["pieces_have"] = torrent.pieces_have;
    item["pieces_num"] = torrent.pieces_num;
    item["total_wasted"] = torrent.total_wasted;
    item["connections_count"] = torrent.connections_count;
    item["connections_limit"] = torrent.connections_limit;
    item["reannounce"] = torrent.reannounce;
    item["reannounce_in"] = torrent.reannounce_in;
    item["has_tracker_error"] = torrent.has_tracker_error;
    item["has_tracker_warning"] = torrent.has_tracker_warning;
    item["has_other_announce_error"] = torrent.has_other_announce_error;
    item["content_path"] = torrent.content_path;
    item["download_path"] = torrent.download_path;
    item["root_path"] = torrent.root_path;
    item["popularity"] = torrent.popularity;
    item["downloaded_session"] = torrent.downloaded_session;
    item["uploaded_session"] = torrent.uploaded_session;
    return item;
}

contracts::WebJson build_group_row(
    const grouping::GroupKey& key,
    const std::vector<const contracts::Torrent*>& recs,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::map<std::string, hr::HrSiteView>* views,
    const std::function<TrackerHealth(const contracts::Torrent&)>* health_provider,
    const std::function<contracts::WebJson(const contracts::Torrent&)>* relocate_provider,
    bool site_provisional) {
    std::vector<contracts::WebJson> members_view;
    members_view.reserve(recs.size());
    for (const contracts::Torrent* rec : recs) {
        TrackerHealth health;
        const TrackerHealth* health_ptr = nullptr;
        if (health_provider) {
            health = (*health_provider)(*rec);
            health_ptr = &health;
        }
        contracts::WebJson relocate;
        const contracts::WebJson* relocate_ptr = nullptr;
        if (relocate_provider) {
            relocate = (*relocate_provider)(*rec);
            relocate_ptr = &relocate;
        }
        members_view.push_back(build_member_row(*rec, confs, nullptr, views,
                                                health_ptr, relocate_ptr, site_provisional));
    }
    const std::size_t n = members_view.size();

    std::int64_t dlspeed = 0, upspeed = 0, uploaded = 0, downloaded = 0;
    std::int64_t size = 0, total_size = 0, amount_left = 0;
    std::int64_t added_on = 0, last_activity = 0;
    double progress = 0.0, availability = 0.0;
    std::int64_t eta = 0;
    int hr_triggered = 0, hr_pending = 0;
    bool first = true;
    for (const contracts::WebJson& m : members_view) {
        dlspeed += m.at("dlspeed").get<std::int64_t>();
        upspeed += m.at("upspeed").get<std::int64_t>();
        uploaded += m.at("uploaded").get<std::int64_t>();
        downloaded += m.at("downloaded").get<std::int64_t>();
        amount_left = first ? m.at("amount_left").get<std::int64_t>()
                            : std::min(amount_left,
                                       m.at("amount_left").get<std::int64_t>());
        size = first ? m.at("size").get<std::int64_t>() : size;
        total_size += m.at("size").get<std::int64_t>();
        added_on = std::max(added_on, m.at("added_on").get<std::int64_t>());
        const std::int64_t la = m.at("last_activity").get<std::int64_t>();
        if (la > 0) last_activity = std::max(last_activity, la);
        progress = std::max(progress, m.at("progress").get<double>());
        availability = std::max(availability, m.at("availability").get<double>());
        const std::int64_t member_eta = m.at("eta").get<std::int64_t>();
        if (member_eta > 0 && member_eta < 8640000) {
            eta = (eta == 0) ? member_eta : std::min(eta, member_eta);
        }
        if (m.at("hr_triggered").get<bool>()) {
            ++hr_triggered;
            if (!m.at("hr_satisfied").get<bool>()) ++hr_pending;
        }
        first = false;
    }
    const double ratio = size > 0 ? round_n(uploaded / static_cast<double>(size), 3)
                                  : 0.0;
    std::int64_t seeding_time = 0;
    for (const contracts::WebJson& m : members_view) {
        seeding_time += m.at("seeding_time").get<std::int64_t>();
    }
    seeding_time = n == 0 ? 0 : seeding_time / static_cast<std::int64_t>(n) /
                                     60 * 60;

    contracts::WebJson item;
    item["key"] = grouping::GroupingModule::group_short_key(key);
    item["name"] = recs.front()->name;
    item["count"] = static_cast<int>(n);
    item["dlspeed"] = dlspeed;
    item["upspeed"] = upspeed;
    item["uploaded"] = uploaded;
    item["size"] = size;
    item["total_size"] = total_size;
    item["added_on"] = added_on;
    item["hr_triggered"] = hr_triggered;
    item["hr_pending"] = hr_pending;
    item["progress"] = progress;
    item["eta"] = eta;
    item["downloaded"] = downloaded;
    item["last_activity"] = last_activity;
    item["amount_left"] = amount_left;
    item["ratio"] = ratio;
    item["seeding_time"] = seeding_time;
    item["availability"] = availability >= 0
        ? contracts::WebJson(availability)
        : contracts::WebJson(nullptr);
    item["cross_group_conflict"] = false;
    // 组级 relocate 聚合(Python group_relocate: priority/mixed/pending/total...)本片未实现,
    // 诚实落 null; 成员行 relocate 已由 provider 投影。
    item["relocate"] = contracts::WebJson(nullptr);
    contracts::WebJson members = contracts::WebJson::array();
    for (const contracts::Torrent* rec : recs) {
        members.push_back(torrent_row_hash(*rec));
    }
    item["members"] = std::move(members);
    return item;
}

SnapshotProjection project_snapshot(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::map<std::string, hr::HrSiteView>* views,
    const std::function<TrackerHealth(const contracts::Torrent&)>* health_provider,
    const std::function<contracts::WebJson(const contracts::Torrent&)>* relocate_provider,
    bool site_provisional,
    grouping::GroupingModule* grouping) {
    // 内部归组/查找仍按记录主键 id; 对外投影值(members/singles/occ_key)用行 hash。
    std::map<grouping::GroupKey, std::vector<std::string>> members_by_id;
    for (const contracts::Torrent& torrent : records) {
        grouping::GroupKey key = record_group_key(torrent);
        // 模块事实源: 已登记到模块索引的记录以真实 file_map 分组键为准; 未命中回落近似键。
        if (grouping) {
            if (const auto mk = grouping->key_of_member(torrent.id)) key = *mk;
        }
        members_by_id[key].push_back(torrent.id);
    }

    // occ_key 内部按 id 寻址(store 查找不变), 组键短指纹挂到成员行上。
    std::map<std::string, std::string> occ_key_by_id;
    for (const auto& [key, ids] : members_by_id) {
        if (ids.size() < 2) continue;
        const std::string short_key =
            grouping::GroupingModule::group_short_key(key);
        for (const std::string& id : ids) occ_key_by_id[id] = short_key;
    }

    SnapshotProjection out;
    out.groups = contracts::WebJson::array();
    out.singles = contracts::WebJson::array();
    out.torrents = contracts::WebJson::array();
    for (const contracts::Torrent& torrent : records) {
        const std::string* occ =
            occ_key_by_id.count(torrent.id) ? &occ_key_by_id[torrent.id]
                                           : nullptr;
        TrackerHealth health;
        const TrackerHealth* health_ptr = nullptr;
        if (health_provider) {
            health = (*health_provider)(torrent);
            health_ptr = &health;
        }
        contracts::WebJson relocate;
        const contracts::WebJson* relocate_ptr = nullptr;
        if (relocate_provider) {
            relocate = (*relocate_provider)(torrent);
            relocate_ptr = &relocate;
        }
        out.torrents.push_back(
            build_seed_row(torrent, confs, occ, views, health_ptr, relocate_ptr, site_provisional));
    }

    // singles = 未归组成员的行 hash 引用数组(前端 memberByHash 索引源 = singles ∪ torrents)。
    for (const auto& [key, ids] : members_by_id) {
        if (ids.size() != 1) continue;
        if (const contracts::TorrentRef ref = records.find(ids.front())) {
            out.singles.push_back(torrent_row_hash(*ref));
        }
    }

    for (const auto& [key, ids] : members_by_id) {
        if (ids.size() < 2) continue;
        std::vector<const contracts::Torrent*> recs;
        for (const std::string& id : ids) {
            if (const contracts::TorrentRef ref = records.find(id)) {
                recs.push_back(ref.get());
            }
        }
        if (recs.empty()) continue;
        out.groups.push_back(
            build_group_row(key, recs, confs, views, health_provider,
                             relocate_provider, site_provisional));
    }
    return out;
}

// ---------------------------------------------------------------------------
// Shows (追剧) aggregation: name-side parse, with an optional file-list fallback
// (refine_with_files) supplied by a per-hash provider. Mirrors
// views_episodes._build_show_row / _build_shows_view field-by-field.
// ---------------------------------------------------------------------------

// Episode key four forms, mirroring ParsedRelease::EpisodeKey and the Python
// tuple used as the per-season nodes map key.
struct ShowsEpKey {
    enum class Type { Pack, Ep, Range, Date };
    Type type = Type::Pack;
    int a = 0;
    int b = 0;
    std::string date;

    // Mirrors views_common._ep_sort_key: pack (0,0,""); ep (0,n,"");
    // range (0,start,""); date (1,0,date). ep/range share the numeric-start
    // group; secondary kind2 puts ep before range, b breaks range ties.
    std::tuple<int, int, int, int, std::string> sort_key() const {
        switch (type) {
            case Type::Pack: return {0, 0, 0, 0, ""};
            case Type::Ep: return {0, a, 0, 0, ""};
            case Type::Range: return {0, a, 1, b, ""};
            case Type::Date: return {1, 0, 0, 0, date};
        }
        return {2, 0, 0, 0, ""};
    }
    bool operator<(const ShowsEpKey& other) const {
        return sort_key() < other.sort_key();
    }
};

ShowsEpKey shows_ep_key(const tvshows::ParsedRelease::EpisodeKey& k) {
    ShowsEpKey out;
    using Type = tvshows::ParsedRelease::EpisodeKey::Type;
    switch (k.type) {
        case Type::Pack: out.type = ShowsEpKey::Type::Pack; break;
        case Type::Ep: out.type = ShowsEpKey::Type::Ep; out.a = k.a; break;
        case Type::Range:
            out.type = ShowsEpKey::Type::Range; out.a = k.a; out.b = k.b;
            break;
        case Type::Date: out.type = ShowsEpKey::Type::Date; out.date = k.date; break;
    }
    return out;
}

contracts::WebJson shows_ep_key_json(const ShowsEpKey& ek) {
    switch (ek.type) {
        case ShowsEpKey::Type::Pack: return contracts::WebJson{"pack"};
        case ShowsEpKey::Type::Ep: return contracts::WebJson{"ep", ek.a};
        case ShowsEpKey::Type::Range:
            return contracts::WebJson{"range", ek.a, ek.b};
        case ShowsEpKey::Type::Date: return contracts::WebJson{"date", ek.date};
    }
    return contracts::WebJson::array();
}

struct ShowsNode {
    std::set<std::string> members;
    std::string best_kind = "other";
    int best_rank = 9;
    std::set<std::string> sites;
    std::int64_t dlspeed = 0;
    std::int64_t upspeed = 0;
    std::int64_t uploaded = 0;
    std::int64_t size = 0;
    double size_progress = -1.0;
    double progress = 1.0;
    std::int64_t added_on = 0;
    int hr_triggered = 0;
    int hr_pending = 0;
};

struct ShowsSeason {
    std::map<ShowsEpKey, ShowsNode> nodes;
};

struct ShowsShow {
    std::map<std::string, int> titles;
    std::map<std::optional<int>, ShowsSeason> seasons;
};

contracts::WebJson build_shows_view(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<ShowsFilesResult(const std::string& hash)>& files_for_hash,
    const std::map<std::string, hr::HrSiteView>* views,
    std::vector<std::string>* pending_hashes) {
    std::map<std::string, ShowsShow> by_show;
    std::vector<std::string> unrecognized;

    for (const contracts::Torrent& torrent : records) {
        const std::string hash =
            torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1;
        tvshows::ParsedRelease parsed = tvshows::parse_release(torrent.name);
        // File-list fallback, mirrors views_episodes._parse_show_member: only
        // season packs / unknowns with a non-empty key may be refined.  A
        // pending result (data source uncovered / empty list / fetch failure)
        // keeps the name-side classification and is recorded for internal
        // observation (pending_hashes); the cache retries after its negative
        // TTL.  This typed path has no search-index rebuild command, so the
        // pending flag stays internal and is never serialized to the HTTP shows
        // payload (Python shows response has no pending field either).
        if ((parsed.kind == tvshows::KIND_SEASON_PACK ||
             parsed.kind == tvshows::KIND_UNKNOWN) &&
            !parsed.key.empty() && files_for_hash) {
            const auto result = files_for_hash(hash);
            if (result.pending) {
                if (pending_hashes != nullptr) pending_hashes->push_back(hash);
            } else {
                parsed = tvshows::refine_with_files(parsed, result.files);
            }
        }
        if (parsed.kind == tvshows::KIND_UNKNOWN || parsed.key.empty()) {
            unrecognized.push_back(hash);
            continue;
        }

        ShowsShow& show = by_show[parsed.key];
        if (!parsed.title.empty()) ++show.titles[parsed.title];

        // Date-kind releases have no numbered season: they land in the None bucket.
        const std::optional<int> skey =
            parsed.kind == tvshows::KIND_DATE ? std::nullopt : parsed.season;
        ShowsSeason& season = show.seasons[skey];
        const ShowsEpKey ek = shows_ep_key(parsed.episode_key());
        ShowsNode& node = season.nodes[ek];

        node.members.insert(hash);
        const std::string kind = derive_kind(torrent);
        const int rank = shows_state_rank(kind);
        if (rank < node.best_rank) {
            node.best_rank = rank;
            node.best_kind = kind;
        }
        node.dlspeed += torrent.download_speed;
        node.upspeed += torrent.upload_speed;
        node.uploaded += torrent.uploaded;
        // Representative version: most complete (highest progress); ties keep
        // the larger size.
        if (torrent.progress > node.size_progress ||
            (torrent.progress == node.size_progress && torrent.size > node.size)) {
            node.size_progress = torrent.progress;
            node.size = torrent.size;
        }
        node.progress = std::min(node.progress, torrent.progress);
        const std::string site = tracker_site_label(confs, torrent.tracker);
        if (!site.empty()) node.sites.insert(site);
        node.added_on = std::max(node.added_on, torrent.added_on);
        const HrMemberVerdict hr = evaluate_member_hr(torrent, confs, views);
        if (hr.triggered) {
            ++node.hr_triggered;
            if (!hr.satisfied) ++node.hr_pending;
        }
    }

    contracts::WebJson rows = contracts::WebJson::array();
    for (auto& [key, show] : by_show) {
        // Display name: title mode; ties break by longer title, then the
        // lexicographically largest title (Python max key count/len/title);
        // all-empty titles fall back to the aggregation key.
        std::string name = key;
        int best_count = -1;
        size_t best_len = 0;
        std::string best_title;
        for (const auto& [title, count] : show.titles) {
            if (count > best_count ||
                (count == best_count && title.size() > best_len) ||
                (count == best_count && title.size() == best_len &&
                 (best_title.empty() || title > best_title))) {
                best_count = count;
                best_len = title.size();
                best_title = title;
            }
        }
        if (best_count >= 0) name = best_title;

        std::vector<std::optional<int>> skeys;
        for (const auto& [skey, season] : show.seasons) skeys.push_back(skey);
        // Numbered seasons first ascending; the None (date) bucket goes last.
        std::sort(skeys.begin(), skeys.end(),
                  [](const std::optional<int>& a, const std::optional<int>& b) {
                      const bool a_none = !a.has_value();
                      const bool b_none = !b.has_value();
                      if (a_none != b_none) return !a_none;
                      if (!a_none) return *a < *b;
                      return false;
                  });

        contracts::WebJson seasons_out = contracts::WebJson::array();
        std::int64_t latest = 0;
        std::int64_t member_total = 0;
        std::int64_t ep_total = 0;
        for (const std::optional<int>& skey : skeys) {
            ShowsSeason& season = show.seasons.at(skey);
            contracts::WebJson eps_out = contracts::WebJson::array();
            std::set<int> covered;
            bool has_pack = false;
            for (const auto& [ep_key, node] : season.nodes) {
                contracts::WebJson ep_out;
                ep_out["key"] = shows_ep_key_json(ep_key);
                ep_out["count"] = static_cast<int>(node.members.size());
                ep_out["state"] = node.best_kind;
                ep_out["dlspeed"] = node.dlspeed;
                ep_out["upspeed"] = node.upspeed;
                ep_out["uploaded"] = node.uploaded;
                ep_out["size"] = node.size;
                ep_out["progress"] = round_n(node.progress, 4);
                ep_out["hr_triggered"] = node.hr_triggered;
                ep_out["hr_pending"] = node.hr_pending;
                contracts::WebJson sites = contracts::WebJson::array();
                for (const std::string& site : node.sites) sites.push_back(site);
                contracts::WebJson members = contracts::WebJson::array();
                for (const std::string& member : node.members) members.push_back(member);
                ep_out["sites"] = std::move(sites);
                ep_out["members"] = std::move(members);
                ep_out["added_on"] = node.added_on;
                eps_out.push_back(std::move(ep_out));

                member_total += static_cast<std::int64_t>(node.members.size());
                ++ep_total;
                latest = std::max(latest, node.added_on);
                if (ep_key.type == ShowsEpKey::Type::Ep) {
                    covered.insert(ep_key.a);
                } else if (ep_key.type == ShowsEpKey::Type::Range) {
                    for (int i = ep_key.a; i <= ep_key.b; ++i) covered.insert(i);
                } else if (ep_key.type == ShowsEpKey::Type::Pack) {
                    has_pack = true;
                }
            }

            contracts::WebJson gaps = contracts::WebJson::array();
            if (!has_pack && !covered.empty()) {
                const int lo = *covered.begin();
                const int hi = *covered.rbegin();
                for (int i = lo; i <= hi; ++i) {
                    if (!covered.count(i)) gaps.push_back(i);
                }
            }

            contracts::WebJson season_out;
            season_out["season"] =
                skey.has_value() ? contracts::WebJson(*skey)
                                 : contracts::WebJson(nullptr);
            season_out["gaps"] = std::move(gaps);
            season_out["episodes"] = std::move(eps_out);
            seasons_out.push_back(std::move(season_out));
        }

        contracts::WebJson row;
        row["key"] = key;
        row["name"] = name;
        row["latest"] = latest;
        row["member_count"] = member_total;
        row["episode_count"] = ep_total;
        row["seasons"] = std::move(seasons_out);
        rows.push_back(std::move(row));
    }

    // Default order: most recently active show first; ties break by name.
    std::sort(rows.begin(), rows.end(),
              [](const contracts::WebJson& a, const contracts::WebJson& b) {
                  const auto la = a.at("latest").get<std::int64_t>();
                  const auto lb = b.at("latest").get<std::int64_t>();
                  if (la != lb) return la > lb;
                  return a.at("name").get<std::string>() <
                         b.at("name").get<std::string>();
              });

    std::sort(unrecognized.begin(), unrecognized.end());
    contracts::WebJson out;
    out["list"] = std::move(rows);
    out["unrecognized"] = std::move(unrecognized);
    return out;
}

AppWebReadModelDeps make_store_deps(
    torrent_store::TorrentStore& store,
    sync_pipeline::SyncPipeline& sync) {
    AppWebReadModelDeps deps;
    // One store snapshot per read: the read model derives the count and the
    // groups/torrents DOM from it (snapshot_groups / snapshot_torrents) and
    // hands the same snapshot to /api/state, so the torrent_count/groups/
    // torrents hooks are not wired here.
    deps.search_revision = [&sync] { return sync.rid(); };
    deps.store_snapshot = [&store] { return store.snapshot(); };
    deps.category_definitions = [&store]() -> contracts::WebJson {
        contracts::WebJson categories = contracts::WebJson::object();
        const std::map<std::string, std::string> paths =
            store.category_paths();
        for (const std::string& name : store.all_categories()) {
            const auto path = paths.find(name);
            categories[name] = {
                {"save_path",
                 path == paths.end() ? contracts::WebJson(nullptr)
                                     : contracts::WebJson(path->second)}};
        }
        return categories;
    };
    deps.tag_definitions = [&store]() -> contracts::WebJson {
        contracts::WebJson tags = contracts::WebJson::array();
        for (const std::string& tag : store.all_tags()) tags.push_back(tag);
        return tags;
    };
    return deps;
}

struct ConfigCommandError : public std::runtime_error {
    int http_status;
    std::string error_code;

    ConfigCommandError(std::string message, int status, std::string code)
        : std::runtime_error(std::move(message)),
          http_status(status),
          error_code(std::move(code)) {}
};

const std::set<std::string>& restart_managed_sections() {
    // Python impact.RESTART_SECTIONS: these are process identity/path and
    // filesystem-singleton fields.  A saved value is not hot-applied; the
    // writer restores the on-disk value and reports the changed paths.
    static const std::set<std::string> sections = {
        "data_dir", "fs", "state_file"};
    return sections;
}

const contracts::WebJson& config_section(
    const contracts::WebJson& document) {
    static const contracts::WebJson empty =
        contracts::WebJson::object();
    if (document.is_object() && document.contains("config") &&
        document.at("config").is_object()) {
        return document.at("config");
    }
    return document.is_object() ? document : empty;
}

contracts::WebJson canonical_yaml_scalars(
    const contracts::WebJson& value) {
    if (value.is_array()) {
        contracts::WebJson result = contracts::WebJson::array();
        for (const auto& item : value) {
            result.push_back(canonical_yaml_scalars(item));
        }
        return result;
    }
    if (value.is_object()) {
        contracts::WebJson result = contracts::WebJson::object();
        for (auto it = value.begin(); it != value.end(); ++it) {
            result[it.key()] = canonical_yaml_scalars(it.value());
        }
        return result;
    }
    if (value.is_boolean()) {
        return value.get<bool>() ? "true" : "false";
    }
    if (value.is_number_integer()) {
        return std::to_string(value.get<long long>());
    }
    if (value.is_number_unsigned()) {
        return std::to_string(value.get<unsigned long long>());
    }
    if (value.is_number_float()) {
        return value.dump();
    }
    // Strings and explicit null retain their YAML/JSON semantics.
    return value;
}

std::vector<std::string> changed_top_level_sections(
    const contracts::WebJson& old_document,
    const contracts::WebJson& new_document) {
    const contracts::WebJson old_config =
        canonical_yaml_scalars(config_section(old_document));
    const contracts::WebJson new_config =
        canonical_yaml_scalars(config_section(new_document));

    std::set<std::string> keys;
    if (old_config.is_object()) {
        for (auto it = old_config.begin(); it != old_config.end(); ++it) {
            keys.insert(it.key());
        }
    }
    if (new_config.is_object()) {
        for (auto it = new_config.begin(); it != new_config.end(); ++it) {
            keys.insert(it.key());
        }
    }

    std::vector<std::string> changes;
    for (const std::string& key : keys) {
        // schema_version is a document stamp, not a runtime config section.
        // Python's parsed-config impact diff does not report it.
        if (key == "schema_version") continue;
        const bool old_present =
            old_config.is_object() && old_config.contains(key);
        const bool new_present =
            new_config.is_object() && new_config.contains(key);
        const contracts::WebJson old_value =
            old_present ? old_config.at(key)
                        : contracts::WebJson(nullptr);
        const contracts::WebJson new_value =
            new_present ? new_config.at(key)
                        : contracts::WebJson(nullptr);
        // Explicit null and a missing key have the same default semantics in
        // Python's parsed Config diff.
        if (old_value != new_value) changes.push_back(key);
    }
    return changes;
}

void restore_restart_sections(
    contracts::WebJson& merged_document,
    const contracts::WebJson& old_document,
    const std::vector<std::string>& changed_paths) {
    if (!merged_document.is_object() ||
        !merged_document.contains("config") ||
        !merged_document.at("config").is_object()) {
        return;
    }

    contracts::WebJson& new_config =
        merged_document.at("config");
    const contracts::WebJson& old_config = config_section(old_document);

    for (const std::string& path : changed_paths) {
        if (!restart_managed_sections().count(path)) continue;
        if (old_config.is_object() && old_config.contains(path) &&
            !old_config.at(path).is_null()) {
            new_config[path] = old_config.at(path);
        } else {
            // Missing or null old value means the field should be deleted,
            // allowing the parser/runtime default to take effect.
            new_config.erase(path);
        }
    }
}

}  // namespace

bool should_observe_tracker_health(const contracts::Torrent& torrent) {
    return should_observe_tracker_health_impl(torrent);
}

contracts::WebJson project_relocate_fragment(
    const relocate::RelocateJob& job, const std::string& torrent_hash) {
    return build_relocate_fragment(job, torrent_hash);
}

contracts::WebJson project_relocate_projection(
    relocate::RelocateModule* relocate, const contracts::Torrent& torrent,
    bool foreign_enabled) {
    if (!relocate) return contracts::WebJson(nullptr);
    const std::string hash = torrent_row_hash(torrent);
    // job 成员命中优先: 与 Python snap.job_for 先行一致; 闸只作用于 foreign 回落分支。
    if (const auto job = relocate->job_for_hash(hash)) {
        return build_relocate_fragment(*job, hash);
    }
    if (!foreign_enabled) return contracts::WebJson(nullptr);
    const auto entry = relocate->foreign_entry(hash);
    if (!entry) return contracts::WebJson(nullptr);
    // 呈现分流单点: 仅 B(终态账旧根命中)/mismatch(清单不一致)出块; A 已由 job 面接管。
    if (entry->kind != "B" && entry->kind != "mismatch") {
        return contracts::WebJson(nullptr);
    }
    return build_relocate_foreign_fragment(*entry);
}

contracts::WebJson merge_qb_categories(
    contracts::WebJson store_categories,
    const std::map<std::string, std::string>& qb_categories) {
    for (const auto& [name, path] : qb_categories) {
        if (!store_categories.contains(name)) {
            store_categories[name] = {{"save_path",
                path.empty() ? contracts::WebJson(nullptr) : contracts::WebJson(path)}};
        } else if (!path.empty()) {
            // 同名分类: qB 非空路径覆盖基底; qB 空路径保留基底不动。
            store_categories[name]["save_path"] = contracts::WebJson(path);
        }
    }
    return store_categories;
}

contracts::WebJson merge_qb_tags(
    std::set<std::string> store_tags, const std::vector<std::string>& qb_tags) {
    for (const std::string& tag : qb_tags) {
        if (!tag.empty()) store_tags.insert(tag);
    }
    contracts::WebJson out = contracts::WebJson::array();
    for (const std::string& tag : store_tags) out.push_back(tag);
    return out;
}

contracts::WebJson torrent_to_web_json(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>* confs,
    const std::map<std::string, hr::HrSiteView>* views) {
    // 独立调用（详情路由/契约测试）：缺省无 conf 上下文, site 回落 Unknown,
    // occ_key 落 null; 行结构与快照 seed 行一致。
    static const std::vector<contracts::TrackerConfigView> empty_confs;
    return build_seed_row(torrent, confs ? *confs : empty_confs, nullptr, views);
}

std::string tracker_error_msg_from_entries(
    const std::vector<contracts::TrackerEntry>& entries) {
    return derive_tracker_error_msg(entries);
}

contracts::WebJson project_tracker_health_fragment(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const TrackerHealth* health) {
    return build_tracker_health_fragment(torrent, confs, health);
}

HrMemberVerdict evaluate_member_hr(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::map<std::string, hr::HrSiteView>* views) {
    const auto matched = match_tracker_conf(confs, torrent.tracker);
    HrMemberVerdict out = evaluate_local_hr(matched ? &*matched : nullptr, torrent);
    if (!matched.has_value()) return out;
    const contracts::TrackerConfigView& conf = *matched;

    // 站点侧判定: 仅当绑定了 enabled 的 hr_check 且本快照带站点视图时接入。
    // 排除态在 hr_judgement 顶部短路(返回 None), 与 Python 一致。
    const hr::HrSiteView* site_view = nullptr;
    if (!out.excluded && conf.hr_check.has_value() && conf.hr_check->enabled && views) {
        const auto it = views->find(conf.name);
        if (it != views->end()) site_view = &it->second;
    }
    if (site_view) {
        out.judged = hr::judge_record(
            site_view, {torrent.hash_v1, torrent.hash_v2}, make_hr_anchor(torrent));
    }

    // 达标: 站点结论优先(对齐 record.check_hr_satisfied)。
    const bool local_satisfied = out.satisfied;
    if (out.judged.has_value()) {
        const auto& j = *out.judged;
        if (j.identity == hr::HrIdentity::Hr) {
            out.satisfied = false;
        } else if (j.identity == hr::HrIdentity::Released) {
            out.satisfied = j.site_satisfied.has_value() ? *j.site_satisfied : local_satisfied;
        } else {
            out.satisfied = local_satisfied;
        }
    } else {
        out.satisfied = local_satisfied;
    }

    // 打标模板展开(对齐 views.py: triggered 后按 satisfied 取完成态/进行态模板)。
    if (out.has_rule && out.triggered) {
        const auto* hr = conf.hr.present ? &conf.hr : nullptr;
        if (out.satisfied) {
            out.hr_tag_done = replace_vars(hr->add_tag_for_satisfied, hr);
            out.hr_category_done = replace_vars(hr->add_category_for_satisfied, hr);
        } else {
            out.hr_tag = replace_vars(hr->add_tag, hr);
            out.hr_category = replace_vars(hr->add_category, hr);
        }
    }
    return out;
}

contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs) {
    const std::function<TrackerHealth(const contracts::Torrent&)> no_health;
    return project_web_rows(records, confs, no_health);
}

contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<TrackerHealth(const contracts::Torrent& torrent)>&
        health_provider) {
    const SnapshotProjection projection =
        project_snapshot(records, confs, nullptr,
                         health_provider ? &health_provider : nullptr);
    contracts::WebJson out;
    out["groups"] = projection.groups;
    out["singles"] = projection.singles;
    out["torrents"] = projection.torrents;
    return out;
}

contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<contracts::WebJson(const contracts::Torrent& torrent)>&
        relocate_provider) {
    const SnapshotProjection projection =
        project_snapshot(records, confs, nullptr, nullptr,
                         relocate_provider ? &relocate_provider : nullptr);
    contracts::WebJson out;
    out["groups"] = projection.groups;
    out["singles"] = projection.singles;
    out["torrents"] = projection.torrents;
    return out;
}

contracts::WebJson project_shows_view(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<ShowsFilesResult(const std::string& hash)>& files_for_hash,
    std::vector<std::string>* pending_hashes) {
    return build_shows_view(records, confs, files_for_hash, nullptr,
                            pending_hashes);
}

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    torrent_store::TorrentStore& store,
    sync_pipeline::SyncPipeline& sync,
    std::function<contracts::WebJson()> speed_mode) {
    AppWebReadModelDeps deps = make_store_deps(store, sync);
    deps.speed_mode = std::move(speed_mode);
    return std::make_shared<AppWebReadModel>(
        std::move(config_path), std::move(config), std::move(deps));
}

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    AppWebReadModelDeps deps) {
    return std::make_shared<AppWebReadModel>(
        std::move(config_path), std::move(config), std::move(deps));
}

WebCommandProcessor::WebCommandProcessor(
    std::shared_ptr<const contracts::ConfigView> initial_config,
    notify::NotifyModule* notify,
    webui::WebuiModule* web,
    std::string config_path,
    std::string backup_dir)
    : initial_config_(std::move(initial_config)),
      current_full_config_(initial_config_),
      notify_(notify),
      web_(web),
      config_path_(std::move(config_path)),
      backup_dir_(std::move(backup_dir)),
      current_notify_(initial_config_ ? initial_config_->notify
                                      : contracts::NotifyConfigView{}),
      current_web_(initial_config_ ? initial_config_->web
                                   : contracts::WebConfigView{}) {}

void WebCommandProcessor::notify_config_updated(
    const std::shared_ptr<const contracts::ConfigView>& updated) {
    if (!updated) return;
    const auto prev_notify = current_notify_;
    const auto prev_web = current_web_;
    const auto next_notify = updated->notify;
    const auto next_web = updated->web;
    const auto notify_result = notify_ ? notify_->apply_config(prev_notify, next_notify)
        : notify::NotifyApplyResult{false, false, true, ""};
    const auto web_result = web_ ? web_->apply_config(next_web)
        : webui::WebConfigApplyResult{false, false, ""};
    if (!notify_result.ok || !web_result.error.empty()) {
        if (notify_) notify_->apply_config(next_notify, prev_notify);
        if (web_) web_->apply_config(prev_web);
        return;
    }
    current_full_config_ = updated;
    current_notify_ = next_notify;
    current_web_ = next_web;
    if (config_updated_) config_updated_(updated);
}

WebCommandProcessResult WebCommandProcessor::process(
    const contracts::WebCommand& command) {
    WebCommandProcessResult outcome;
    try {
        if (command.type == "ping") {
            outcome.result["pong"] = true;
            return outcome;
        }
        if (command.type == "save_config" ||
            command.type == "reload_config") {
            return process_config_command(command, command.type);
        }
        // Only the whitelisted extension write commands may reach the domain
        // handler; arbitrary /api/commands types stay rejected (F1).
        static const std::set<std::string> kDomainCommands = {
            "create_category", "edit_category", "remove_categories",
            "create_tags", "delete_tags", "speed_override",
            "speed_alt_set", "speed_alt_toggle"};
        if (domain_handler_ &&
            (kDomainCommands.count(command.type) ||
             torrent_cmds_command_names().count(command.type) ||
             torrent_bulk_command_names().count(command.type) ||
             misc_command_names().count(command.type) ||
             hr_backup_command_names().count(command.type) ||
             traffic_monitor_command_names().count(command.type) ||
             transfer_command_names().count(command.type))) {
            return domain_handler_(command);
        }
        throw ConfigCommandError(
            "暂不支持的 Web 命令类型: " + command.type, 400,
            "unsupported_command");
    } catch (const ConfigCommandError& error) {
        outcome.error = error.what();
        outcome.http_status = error.http_status;
        outcome.error_code = error.error_code;
        outcome.result["accepted"] = false;
        outcome.result["applied_in_memory"] = false;
        outcome.result["persisted"] = false;
        outcome.result["http_status"] = error.http_status;
        outcome.result["error_code"] = error.error_code;
        return outcome;
    } catch (const std::exception& error) {
        outcome.error = error.what();
        outcome.http_status = 500;
        outcome.error_code = "command_failed";
        outcome.result["accepted"] = false;
        outcome.result["applied_in_memory"] = false;
        outcome.result["persisted"] = false;
        outcome.result["http_status"] = 500;
        outcome.result["error_code"] = "command_failed";
        return outcome;
    }
}

WebCommandProcessResult WebCommandProcessor::preview_config(
    const contracts::WebJson& request_body) {
    WebCommandProcessResult outcome;
    outcome.result["changes"] = contracts::WebJson::array();
    outcome.result["restart_required"] = contracts::WebJson::array();

    try {
        if (!request_body.is_object() ||
            !request_body.contains("tree") ||
            !request_body.at("tree").is_object()) {
            throw ConfigCommandError(
                "tree 必须是对象", 400, "invalid_config_tree");
        }

        if (config_path_.empty()) {
            throw ConfigCommandError(
                "未配置固定配置文件路径，不能预览配置", 500,
                "config_path_missing");
        }

        contracts::WebJson disk_tree = contracts::WebJson::object();
        try {
            disk_tree = platform::parse_yaml_file(config_path_);
        } catch (const std::exception&) {
            std::ifstream probe(config_path_);
            if (!probe.good()) {
                throw ConfigCommandError(
                    "无法读取磁盘配置: " + config_path_, 500,
                    "config_read_failed");
            }
            throw ConfigCommandError(
                "磁盘配置不是合法的 YAML/JSON: " + config_path_, 400,
                "config_validation_failed");
        }

        contracts::WebJson incoming_document = request_body.at("tree");
        if (!incoming_document.contains("config") ||
            !incoming_document.at("config").is_object()) {
            incoming_document =
                contracts::WebJson::object({{"config", incoming_document}});
        }

        contracts::WebJson merged =
            config_runtime::merge_config_documents(disk_tree,
                                                   incoming_document);
        const auto masked =
            config_runtime::restore_masked_values(merged, disk_tree);
        if (!masked.ok) {
            std::string joined;
            for (const auto& path : masked.missing) {
                if (!joined.empty()) joined += "; ";
                joined += path;
            }
            throw ConfigCommandError(
                "存在无法从磁盘还原的敏感字段: " + joined, 400,
                "mask_restore_failed");
        }

        // Mirrors load_config: null and exact empty strings are unset and
        // removed before validation and parsed-config diffing.  Whitespace
        // is not trimmed by strip_none; validation rejects an explicit
        // whitespace-only state_file before derivation or restore runs.
        // The site-level HR tri-state exception is handled by strip_none.
        merged = config_runtime::strip_none(merged);

        const auto validation = config_runtime::validate_config(merged);
        if (!validation.empty()) {
            std::string joined;
            for (const auto& item : validation) {
                if (!joined.empty()) joined += "; ";
                joined += item;
            }
            throw ConfigCommandError(joined, 400,
                                     "config_validation_failed");
        }

        std::vector<std::string> requested_changes =
            changed_top_level_sections(disk_tree, merged);

        const contracts::WebJson& old_config_section =
            config_section(disk_tree);
        const contracts::WebJson& new_config_section =
            config_section(merged);
        const bool data_dir_changed =
            std::find(requested_changes.begin(), requested_changes.end(),
                      "data_dir") != requested_changes.end();
        const bool state_file_explicitly_present =
            has_explicit_state_file(old_config_section) ||
            has_explicit_state_file(new_config_section);
        if (data_dir_changed && !state_file_explicitly_present &&
            std::find(requested_changes.begin(), requested_changes.end(),
                      "state_file") == requested_changes.end()) {
            requested_changes.push_back("state_file");
            std::sort(requested_changes.begin(),
                      requested_changes.end());
        }

        std::vector<std::string> restart_paths;
        for (const std::string& path : requested_changes) {
            if (restart_managed_sections().count(path)) {
                restart_paths.push_back(path);
            }
        }
        restore_restart_sections(merged, disk_tree, requested_changes);
        stamp_config_schema_version(merged);

        contracts::WebJson changes_json = contracts::WebJson::array();
        for (const std::string& path : requested_changes) {
            changes_json.push_back(path);
        }
        contracts::WebJson restart_json = contracts::WebJson::array();
        for (const std::string& path : restart_paths) {
            restart_json.push_back(path);
        }

        // Validation, diffing, restart restoration and version stamping all
        // operate on the plaintext merge.  The HTTP preview must never emit
        // restored secrets or URL userinfo.
        contracts::WebJson masked_preview = merged;
        mask_sensitive_config(masked_preview);
        outcome.result["yaml"] = masked_preview.dump(2, ' ', false);
        outcome.result["format"] = "json-compatible-yaml";
        outcome.result["changes"] = std::move(changes_json);
        outcome.result["restart_required"] = std::move(restart_json);
        outcome.result["persisted"] = false;
        outcome.result["preview"] = true;
        outcome.http_status = 200;
        return outcome;
    } catch (const ConfigCommandError& error) {
        outcome.error = error.what();
        outcome.http_status = error.http_status;
        outcome.error_code = error.error_code;
        outcome.result["error"] = error.what();
        outcome.result["error_code"] = error.error_code;
        outcome.result["persisted"] = false;
        return outcome;
    } catch (const std::exception& error) {
        outcome.error = error.what();
        outcome.http_status = 500;
        outcome.error_code = "config_preview_failed";
        outcome.result["error"] = error.what();
        outcome.result["error_code"] = "config_preview_failed";
        outcome.result["persisted"] = false;
        return outcome;
    }
}

WebCommandProcessResult WebCommandProcessor::process_config_command(
    const contracts::WebCommand& command,
    const std::string& command_type) {
    WebCommandProcessResult outcome;
    const contracts::WebJson& payload = command.payload;
    const contracts::WebJson* root = nullptr;
    if (payload.contains("tree") && payload.at("tree").is_object()) {
        root = &payload.at("tree");
    } else if (payload.contains("config") &&
               payload.at("config").is_object()) {
        root = &payload.at("config");
    } else if (payload.is_object()) {
        root = &payload;
    }
    if (!root) {
        throw ConfigCommandError("配置命令缺少 tree/config 对象", 400,
                                  "invalid_config_tree");
    }

    outcome.result["changes"] = contracts::WebJson::array();
    outcome.result["restart_required"] =
        contracts::WebJson::array();

    const bool is_save = command_type == "save_config";
    contracts::WebJson disk_tree = contracts::WebJson::object();
    contracts::WebJson settings = contracts::WebJson::object();
    std::vector<std::string> requested_changes;
    std::vector<std::string> restart_paths;
    bool disk_available = false;
    std::shared_ptr<const contracts::ConfigView> next_full =
        current_full_config_;
    contracts::NotifyConfigView next_notify = current_notify_;
    contracts::WebConfigView next_web = current_web_;

    if (!config_path_.empty()) {
        try {
            disk_tree = platform::parse_yaml_file(config_path_);
            disk_available = true;
        } catch (const std::exception&) {
            if (is_save) {
                disk_tree = contracts::WebJson::object();
            } else {
                std::ifstream probe(config_path_);
                if (!probe.good()) {
                    throw ConfigCommandError(
                        "无法读取磁盘配置: " + config_path_, 500,
                        "config_read_failed");
                }
                throw ConfigCommandError(
                    "磁盘配置不是合法的 YAML/JSON: " + config_path_, 400,
                    "config_validation_failed");
            }
        }

        if (!is_save) {
            const auto loaded =
                config_runtime::load_config_file(config_path_);
            if (!loaded.config || !loaded.errors.empty()) {
                std::string joined;
                for (const auto& item : loaded.errors) {
                    if (!joined.empty()) joined += "; ";
                    joined += item;
                }
                throw ConfigCommandError(
                    joined.empty() ? "磁盘配置校验失败" : joined, 400,
                    "config_validation_failed");
            }
            next_full = loaded.config;
            settings = loaded.document.contains("config") &&
                               loaded.document.at("config").is_object()
                           ? loaded.document.at("config")
                           : contracts::WebJson::object();
            outcome.result["persisted"] = false;
            outcome.result["reloaded"] = true;
            outcome.result["config_path"] = config_path_;
            outcome.result["changes"] = contracts::WebJson::array();
            outcome.result["restart_required"] =
                contracts::WebJson::array();
        } else {
            contracts::WebJson incoming_document = *root;
            if (!incoming_document.contains("config") ||
                !incoming_document.at("config").is_object()) {
                incoming_document =
                    contracts::WebJson::object({{"config", *root}});
            }

            contracts::WebJson merged =
                config_runtime::merge_config_documents(disk_tree,
                                                       incoming_document);
            const auto masked =
                config_runtime::restore_masked_values(merged, disk_tree);
            if (!masked.ok) {
                std::string joined;
                for (const auto& path : masked.missing) {
                    if (!joined.empty()) joined += "; ";
                    joined += path;
                }
                throw ConfigCommandError(
                    "存在无法从磁盘还原的敏感字段: " + joined, 400,
                    "mask_restore_failed");
            }

            // Mirror load_config's null/exact-empty normalization before
            // validation and diffing.  Whitespace-only state_file remains
            // an invalid explicit value and fails before diff, derivation,
            // R-level restore, backup or write.  The HR tri-state exception
            // is handled inside strip_none.
            merged = config_runtime::strip_none(merged);

            const auto validation =
                config_runtime::validate_config(merged);
            if (!validation.empty()) {
                std::string joined;
                for (const auto& item : validation) {
                    if (!joined.empty()) joined += "; ";
                    joined += item;
                }
                throw ConfigCommandError(joined, 400,
                                         "config_validation_failed");
            }

            // Python computes the requested diff and R-level paths before
            // restoring process-managed fields.  Validation therefore sees
            // the submitted value, while the persisted and reloaded tree uses
            // the previous values (or deletes missing old values).
            requested_changes =
                changed_top_level_sections(disk_tree, merged);

            // state_file is derived from data_dir when no explicit value is
            // present.  The raw YAML diff therefore needs the parsed-config
            // relationship for this R-level field.
            const contracts::WebJson& old_config_section =
                config_section(disk_tree);
            const contracts::WebJson& new_config_section =
                config_section(merged);
            const bool data_dir_changed =
                std::find(requested_changes.begin(),
                          requested_changes.end(), "data_dir") !=
                requested_changes.end();
            const bool state_file_explicitly_present =
                has_explicit_state_file(old_config_section) ||
                has_explicit_state_file(new_config_section);
            if (data_dir_changed && !state_file_explicitly_present &&
                std::find(requested_changes.begin(),
                          requested_changes.end(), "state_file") ==
                    requested_changes.end()) {
                requested_changes.push_back("state_file");
                std::sort(requested_changes.begin(),
                          requested_changes.end());
            }

            for (const std::string& path : requested_changes) {
                if (restart_managed_sections().count(path)) {
                    restart_paths.push_back(path);
                }
            }
            restore_restart_sections(merged, disk_tree,
                                     requested_changes);
            stamp_config_schema_version(merged);

            const auto write_result =
                config_runtime::write_config_document(
                    config_path_, backup_dir_, merged);
            if (!write_result.ok) {
                throw ConfigCommandError(write_result.error,
                                         write_result.http_status,
                                         write_result.error_code);
            }
            if (!write_result.reloaded.config) {
                throw ConfigCommandError(
                    write_result.error.empty()
                        ? "写盘后重新加载配置失败"
                        : write_result.error,
                    write_result.http_status,
                    write_result.error_code);
            }
            next_full = write_result.reloaded.config;
            settings =
                write_result.reloaded.document.contains("config") &&
                        write_result.reloaded.document.at("config").is_object()
                    ? write_result.reloaded.document.at("config")
                    : contracts::WebJson::object();

            outcome.result["persisted"] = true;
            outcome.result["backup_created"] = write_result.backup_created;
            outcome.result["backup_path"] =
                write_result.backup_path.string();
            outcome.result["config_path"] = config_path_;
            outcome.result["reloaded"] = true;

            contracts::WebJson changes_json =
                contracts::WebJson::array();
            for (const std::string& path : requested_changes) {
                changes_json.push_back(path);
            }
            outcome.result["changes"] = std::move(changes_json);

            contracts::WebJson restart_json =
                contracts::WebJson::array();
            for (const std::string& path : restart_paths) {
                restart_json.push_back(path);
            }
            outcome.result["restart_required"] =
                std::move(restart_json);
        }
    } else {
        // Legacy in-memory path for embeddings/tests without a fixed config
        // path.  Production run_app always supplies the CLI config path.
        contracts::WebJson validation_document = *root;
        if (root->contains("config") && root->at("config").is_object()) {
            settings = root->at("config");
        } else {
            validation_document =
                contracts::WebJson::object({{"config", *root}});
            settings = validation_document.at("config");
        }
        const auto validation =
            config_runtime::validate_config(validation_document);
        if (!validation.empty()) {
            std::string joined;
            for (const auto& item : validation) {
                if (!joined.empty()) joined += "; ";
                joined += item;
            }
            throw ConfigCommandError(joined, 400,
                                     "config_validation_failed");
        }
        outcome.result["persisted"] = false;
        outcome.result["disk_enabled"] = false;
        outcome.result["reloaded"] = false;
    }

    if (settings.contains("notify")) {
        next_notify =
            config_runtime::parse_notify_config(settings.at("notify"));
    }
    if (settings.contains("web")) {
        next_web =
            config_runtime::parse_web_config(settings.at("web"));
    }

    const auto notify_result =
        notify_ ? notify_->apply_config(
                      current_full_config_ ? current_full_config_->notify
                                           : contracts::NotifyConfigView{},
                      next_notify)
                : notify::NotifyApplyResult{false, false, true, ""};
    const auto web_result =
        web_ ? web_->apply_config(next_web)
             : webui::WebConfigApplyResult{false, false, ""};

    outcome.result["accepted"] = true;
    outcome.result["applied_in_memory"] = true;
    outcome.result["command"] = command_type;
    outcome.result["notify"] = {
        {"changed", notify_result.changed},
        {"mounted", notify_result.mounted},
        {"ok", notify_result.ok},
        {"error", notify_result.error}};
    outcome.result["web"] = {
        {"changed", web_result.changed},
        {"restart_required", web_result.restart_required},
        {"error", web_result.error}};

    if (!notify_result.ok || !web_result.error.empty()) {
        const bool notify_failure = !notify_result.ok;
        outcome.error = notify_failure ? notify_result.error
                                       : web_result.error;
        outcome.http_status = 502;
        outcome.error_code = notify_failure
                                 ? "notify_apply_failed"
                                 : "web_apply_failed";

        std::string rollback_error;
        bool rollback_ok = true;
        if (notify_) {
            // The failed apply already replaced the module's internal config
            // with next_notify.  Pass that attempted value as the diff base so
            // restoring current_notify_ is recognized as a real remount.
            const auto notify_rollback = notify_->apply_config(
                next_notify, current_notify_);
            if (!notify_rollback.ok) {
                rollback_ok = false;
                if (!rollback_error.empty()) rollback_error += "; ";
                rollback_error += notify_rollback.error;
            }
        }
        if (web_) {
            const auto web_rollback = web_->apply_config(current_web_);
            if (!web_rollback.error.empty()) {
                rollback_ok = false;
                if (!rollback_error.empty()) rollback_error += "; ";
                rollback_error += web_rollback.error;
            }
        }

        outcome.result["accepted"] = false;
        outcome.result["applied_in_memory"] = false;
        outcome.result["http_status"] = 502;
        outcome.result["error_code"] = outcome.error_code;
        outcome.result["rollback"] = {
            {"attempted", true},
            {"ok", rollback_ok},
            {"error", rollback_error}};
        if (!rollback_ok) {
            outcome.result["rollback_error"] = rollback_error;
        }
        return outcome;
    }

    current_full_config_ = std::move(next_full);
    current_notify_ = std::move(next_notify);
    current_web_ = std::move(next_web);

    if (config_updated_ && current_full_config_) {
        config_updated_(current_full_config_);
    }
    return outcome;
}

void drain_web_commands(webui::WebuiModule& web,
                         WebCommandProcessor& processor) {
    while (auto command = web.drain_command()) {
        const auto outcome = processor.process(*command);
        contracts::WebJson result = outcome.result;
        if (!outcome.error.empty()) {
            result["http_status"] = outcome.http_status;
            result["error_code"] = outcome.error_code;
        }
        web.complete_command(command->id, result, outcome.error);
    }
}

std::shared_ptr<transfer::TransferDownloaderPort> make_qb_transfer_target_adapter(
    const contracts::TransferTargetView& target) {
    return std::make_shared<QbTransferTargetAdapter>(target);
}

std::unique_ptr<speed_policy::SpeedCurveStateSlice> make_speed_curve_slice(
    state_ledger::StateLedger& ledger) {
    return std::make_unique<LedgerSpeedCurveSlice>(ledger);
}

std::unique_ptr<fuse::FuseStateSlice> make_fuse_state_slice(
    state_ledger::StateLedger& ledger) {
    return std::make_unique<LedgerFuseStateSlice>(ledger);
}

std::unique_ptr<transfer::TransferStateSlice> make_transfer_state_slice(
    state_ledger::StateLedger& ledger) {
    return std::make_unique<LedgerTransferStateSlice>(ledger);
}

namespace {

// L2 结构级变更判据(对齐 Python rules_mod._rebuild_needed): rules 段 + tracker 绑定三元组
// (domains/rules/groups, 增删视同) + runtime.interval + delete_tags +
// delete_tags_if_has_no_torrents + global_speed_limit_curve(speed_policy)。其余段(web/notify/
// traffic/relocate/...)运行时现读, 不触发 queue_rebuilt。rules/tracker 部分复用 RuleEngine
// 既有 rebuild_needed, 不改动其语义。
bool speed_policy_equal(const contracts::SpeedPolicyConfigView& a,
                        const contracts::SpeedPolicyConfigView& b) {
    if (a.enabled != b.enabled || a.interval_seconds != b.interval_seconds) return false;
    if (a.curves.size() != b.curves.size()) return false;
    for (std::size_t i = 0; i < a.curves.size(); ++i) {
        const auto& ca = a.curves[i];
        const auto& cb = b.curves[i];
        if (ca.period != cb.period) return false;
        const auto eq_points = [](const std::optional<std::vector<contracts::SpeedCurvePointView>>& x,
                                  const std::optional<std::vector<contracts::SpeedCurvePointView>>& y) {
            if (x.has_value() != y.has_value()) return false;
            if (!x) return true;
            if (x->size() != y->size()) return false;
            for (std::size_t k = 0; k < x->size(); ++k) {
                if ((*x)[k].threshold_bytes != (*y)[k].threshold_bytes ||
                    (*x)[k].speed_bytes_per_second != (*y)[k].speed_bytes_per_second) return false;
            }
            return true;
        };
        if (!eq_points(ca.upload_points, cb.upload_points) ||
            !eq_points(ca.download_points, cb.download_points)) return false;
    }
    return true;
}

}  // namespace

bool auto_qb::app::config_structural_rebuild_needed(const contracts::ConfigView& old_cfg,
                                                     const contracts::ConfigView& next_cfg) {
    if (rules::RuleEngine::rebuild_needed(old_cfg, next_cfg)) return true;
    const double old_interval = old_cfg.runtime ? old_cfg.runtime->interval : 60.0;
    const double next_interval = next_cfg.runtime ? next_cfg.runtime->interval : 60.0;
    if (old_interval != next_interval) return true;
    if (old_cfg.delete_tags != next_cfg.delete_tags) return true;
    if (old_cfg.delete_tags_if_has_no_torrents != next_cfg.delete_tags_if_has_no_torrents) return true;
    if (old_cfg.speed_policy.has_value() != next_cfg.speed_policy.has_value()) return true;
    if (old_cfg.speed_policy && next_cfg.speed_policy &&
        !speed_policy_equal(*old_cfg.speed_policy, *next_cfg.speed_policy)) return true;
    return false;
}

void auto_qb::app::apply_config_updated_commit(
    std::shared_ptr<const contracts::ConfigView>& loaded_config,
    std::shared_ptr<const contracts::ConfigView> updated,
    std::atomic<std::shared_ptr<const contracts::ConfigView>>* live_config,
    webui::WebuiModule* web,
    contracts::WebReadModelPort* web_read_model,
    sync_pipeline::StageBoard& board,
    const std::function<void(std::function<void()>)>& post) {
    // 1) 先截旧值; 2) 换 loaded.config; 3) 刷新 live_config/web 视图与读模型失效。事件必须在
    // 配置换完之后才投递, 与 run_app 生产闭包同序。
    const auto old = loaded_config;
    loaded_config = updated;
    if (live_config) live_config->store(updated);
    if (web) {
        web->set_config_view(updated);
        web->invalidate_read_model();
    }
    if (web_read_model) web_read_model->invalidate_state();
    // L2 结构级变更: 经 post 投递器统一在任务线发 queue_rebuilt; 不在 Web/请求线程直改领域状态。
    // post 为空(--once 无事件循环/投递器): 不崩、不发。
    if (old && updated && config_structural_rebuild_needed(*old, *updated) && post) {
        post([&board] { board.emit_queue_rebuilt(); });
    }
}

contracts::WebJson auto_qb::app::production_claimed_config_sections() {
    // 聚合顺序对齐 Python qbmanager 装配清单（logging -> notify -> webui -> hr -> tracker ->
    // traffic_snapshot/speed_curve -> maintenance -> grouping -> ops -> rules -> relocate -> fuse）。
    // C++ 模块边界与 Python 不同: platform 认领 logging; traffic_monitor 同时认领
    // traffic_source / qb_traffic; speed_policy 认领曲线与来源段（认领名用 C++ 模块名）。
    return contracts::aggregate_config_claims({
        platform::config_claim(),
        notify::NotifyModule::config_claim(),
        webui::WebuiModule::config_claim(),
        hr::HrModule::config_claim(),
        tracker::TrackerModule::config_claim(),
        traffic_monitor::TrafficMonitorModule::config_claim(),
        speed_policy::SpeedPolicyModule::config_claim(),
        maintenance::MaintenanceModule::config_claim(),
        grouping::GroupingModule::config_claim(),
        ops::OpsModule::config_claim(),
        rules::RuleEngine::config_claim(),
        relocate::RelocateModule::config_claim(),
        fuse::FuseModule::config_claim(),
    });
}

namespace {

class QbAppWebSpeedPort final : public AppWebSpeedReadPort {
public:
    explicit QbAppWebSpeedPort(qb_client::QbClient& qb) : qb_(qb) {}

    std::optional<int> speed_limits_mode() override {
        return qb_.speed_limits_mode();
    }

    std::optional<std::pair<std::int64_t, std::int64_t>>
    alt_speed_limits_kib() override {
        if (const auto alt = qb_.alt_speed_limits()) {
            return std::make_pair(alt->upload_kib, alt->download_kib);
        }
        return std::nullopt;
    }

    std::optional<std::pair<std::int64_t, std::int64_t>>
    global_speed_limits_kib() override {
        return qb_.global_speed_limits_kib();
    }

private:
    qb_client::QbClient& qb_;
};


}  // namespace

std::unique_ptr<AppWebSpeedReadPort> make_qb_app_web_speed_port(
    qb_client::QbClient& qb) {
    return std::make_unique<QbAppWebSpeedPort>(qb);
}

std::function<contracts::WebJson()> make_qb_server_state_reader(
    qb_client::QbClient& qb) {
    return [&qb] { return qb.server_state(); };
}

namespace {

constexpr const char* kTrafficClosedReason =
    "流量来源已关闭(traffic_source.enabled=false): 已停止取数";
constexpr const char* kTrafficMissingReason =
    "数据源未配置: 需要 config.traffic_source.traffic_monitor.dat_path";

contracts::WebJson traffic_period(const char* period, const char* label,
                                  std::int64_t up, std::int64_t down) {
    contracts::WebJson p;
    p["period"] = period;
    p["label"] = label;
    p["up"] = up;
    p["down"] = down;
    return p;
}

contracts::WebJson traffic_null_target_actual() {
    contracts::WebJson target;
    target["up"] = nullptr;
    target["down"] = nullptr;
    contracts::WebJson actual;
    actual["up"] = nullptr;
    actual["down"] = nullptr;
    contracts::WebJson both;
    both["target"] = std::move(target);
    both["actual"] = std::move(actual);
    return both;
}

contracts::WebJson traffic_reason(std::string code, std::string text) {
    contracts::WebJson r;
    r["dir"] = "";
    r["code"] = std::move(code);
    r["text"] = std::move(text);
    return r;
}

}  // namespace

// Projects the C++ traffic snapshot onto the Python `public_traffic_view`
// shape for /api/status and every /api/state route.  C++ has no GTM anomaly or
// caliber producer.  gtm_anomaly mirrors the Python optional segment: omitted on
// the stale/normal snapshot branches (Python only publishes it via
// publish_anomaly; an absent key means "no anomaly"), while the off branch
// keeps an explicit null to match publish_off.  caliber stays null (registered
// data gap); history and caliber.series are intentionally omitted from poll
// payloads.
contracts::WebJson project_traffic_view(
    const std::optional<contracts::TrafficSnapshotView>& snapshot,
    const contracts::ConfigView& config) {
    contracts::WebJson view;
    const bool source_enabled = config.traffic_source.enabled;

    const bool no_snapshot = !snapshot.has_value();
    const bool internal_off =
        snapshot.has_value() && snapshot->source_state == "off";

    if (!source_enabled) {
        // Python traffic_snapshot_mod.publish_off: the traffic_source total
        // switch disabled publishes the off tree — source.state/top state = off,
        // periods cleared, limit reset to disabled, source_off wording.
        contracts::WebJson source;
        source["state"] = "off";
        source["reasons"] = contracts::WebJson::array(
            {traffic_reason("source_off", kTrafficClosedReason)});
        contracts::WebJson periods = contracts::WebJson::array();
        contracts::WebJson limit = traffic_null_target_actual();
        limit["reasons"] = contracts::WebJson::array();
        limit["state"] = "disabled";
        view["state"] = "off";
        view["ts"] = 0.0;
        view["date"] = "";
        view["source"] = std::move(source);
        view["periods"] = std::move(periods);
        view["limit"] = std::move(limit);
        // publish_off clears the anomaly segment explicitly (None); keep the
        // null key to match that shape.
        view["gtm_anomaly"] = nullptr;
        view["caliber"] = nullptr;
        return view;
    }

    if (no_snapshot || internal_off) {
        // Switch enabled but no usable traffic data (not yet published, or the
        // module's internal initial/empty snapshot) -> Python stale source_missing
        // seed tree: two zero periods, source_missing wording, limit disabled.
        contracts::WebJson source;
        source["state"] = "stale";
        source["reasons"] = contracts::WebJson::array(
            {traffic_reason("source_missing", kTrafficMissingReason)});
        contracts::WebJson periods = contracts::WebJson::array({
            traffic_period("day", "今日", 0, 0),
            traffic_period("month", "本月", 0, 0)});
        contracts::WebJson limit = traffic_null_target_actual();
        limit["reasons"] = contracts::WebJson::array();
        limit["state"] = "disabled";
        view["state"] = "stale";
        view["ts"] = 0.0;
        view["date"] = "";
        view["source"] = std::move(source);
        view["periods"] = std::move(periods);
        view["limit"] = std::move(limit);
        // stale: caliber 清空; gtm_anomaly 保留快照已发布的旧段(显式 null 或对象), 未发布则省略。
        view["caliber"] = nullptr;
        if (snapshot.has_value() && snapshot->anomaly.has_value()) {
            view["gtm_anomaly"] = *snapshot->anomaly;
        }
        return view;
    }

    const auto& snap = *snapshot;
    contracts::WebJson source;
    source["state"] = snap.source_state;
    // 段已发布但来源不可用/关闭时, reasons 按快照带来的原因码/文案(对齐 Python publish_source(stale)
    // 直接落 reader fail.code/text); 缺省回落 source_missing / source_off 种子文案。
    if (snap.source_state == "stale") {
        const std::string code = snap.reason_code.empty() ? "source_missing" : snap.reason_code;
        const std::string text = snap.reason_text.empty() ? kTrafficMissingReason : snap.reason_text;
        source["reasons"] = contracts::WebJson::array({traffic_reason(code, text)});
    } else if (snap.source_state == "off") {
        source["reasons"] = contracts::WebJson::array(
            {traffic_reason("source_off", kTrafficClosedReason)});
    } else {
        source["reasons"] = contracts::WebJson::array();
    }
    contracts::WebJson periods = contracts::WebJson::array({
        traffic_period("day", "今日", snap.day_up, snap.day_down),
        traffic_period("month", "本月", snap.month_up, snap.month_down)});

    contracts::WebJson target;
    target["up"] = snap.speed_curve.upload_kib.has_value()
        ? contracts::WebJson(*snap.speed_curve.upload_kib) : nullptr;
    target["down"] = snap.speed_curve.download_kib.has_value()
        ? contracts::WebJson(*snap.speed_curve.download_kib) : nullptr;
    contracts::WebJson actual;
    actual["up"] = snap.speed_curve.actual_upload_kib.has_value()
        ? contracts::WebJson(*snap.speed_curve.actual_upload_kib) : nullptr;
    actual["down"] = snap.speed_curve.actual_download_kib.has_value()
        ? contracts::WebJson(*snap.speed_curve.actual_download_kib) : nullptr;
    contracts::WebJson reasons = contracts::WebJson::array();
    for (const auto& reason : snap.speed_curve.reasons) {
        contracts::WebJson r;
        r["dir"] = reason.direction;
        r["code"] = reason.code;
        r["text"] = reason.message;
        reasons.push_back(std::move(r));
    }
    contracts::WebJson limit;
    limit["target"] = std::move(target);
    limit["actual"] = std::move(actual);
    limit["reasons"] = std::move(reasons);
    limit["state"] = snap.speed_curve.state;

    view["state"] = snap.state;
    view["ts"] = snap.ts;
    view["date"] = snap.date;
    view["source"] = std::move(source);
    view["periods"] = std::move(periods);
    view["limit"] = std::move(limit);
    // caliber: ok 段持有完整束(含 series); 轮询投影摘 series(对齐 public_traffic_view)。
    if (snap.caliber.has_value()) {
        view["caliber"] = project_poll_caliber(*snap.caliber);
    } else {
        view["caliber"] = nullptr;
    }
    // gtm_anomaly: 已发布才在(对象或 null); 未发布省略, 不伪造。
    if (snap.anomaly.has_value()) {
        view["gtm_anomaly"] = *snap.anomaly;
    }
    return view;
}

std::pair<bool, contracts::WebJson> speed_mode_curve(
    const contracts::WebJson& traffic_view,
    const contracts::ConfigView& config) {
    std::string traffic_state;
    if (traffic_view.is_object() && traffic_view.contains("state") &&
        traffic_view["state"].is_string()) {
        traffic_state = traffic_view["state"].get<std::string>();
    }
    // Python torrent_detail.py: stale still counts as enabled; only an empty
    // / "disabled" state means off.
    bool curve_enabled =
        !(traffic_state.empty() || traffic_state == "disabled");
    if (config.speed_policy.has_value() && !config.speed_policy->enabled) {
        curve_enabled = false;
    }

    if (!curve_enabled) {
        return {false, contracts::WebJson(nullptr)};
    }

    const contracts::WebJson* target = nullptr;
    if (traffic_view.is_object()) {
        if (const auto limit = traffic_view.find("limit");
            limit != traffic_view.end() && limit->is_object()) {
            if (const auto t = limit->find("target");
                t != limit->end() && t->is_object()) {
                target = &*t;
            }
        }
    }
    auto kib = [&](const char* key) -> contracts::WebJson {
        if (!target) return nullptr;
        const auto it = target->find(key);
        if (it == target->end()) return nullptr;
        return *it;
    };
    contracts::WebJson target_out;
    target_out["upload_kib"] = kib("up");
    target_out["download_kib"] = kib("down");
    return {true, std::move(target_out)};
}

contracts::WebJson apply_live_alt_speed(contracts::WebJson speed,
                                        AppWebSpeedReadPort& qb) {
    // Python all-or-nothing (torrent_detail.py): the three qB reads (current
    // main limits, alt mode, alt limits) share one window; any failure or
    // missing value leaves current/alt_on/alt_current all null, never fabricated.
    try {
        const auto mode = qb.speed_limits_mode();
        const auto alt = qb.alt_speed_limits_kib();
        const auto current = qb.global_speed_limits_kib();
        if (!mode || !alt || !current) {
            speed["alt_on"] = nullptr;
            speed["alt_current"] = nullptr;
            speed["current"] = nullptr;
            return speed;
        }
        speed["alt_on"] = (*mode == 1);
        speed["alt_current"] = contracts::WebJson{
            {"upload_limit", alt->first},
            {"download_limit", alt->second}};
        speed["current"] = contracts::WebJson{
            {"upload_limit", current->first},
            {"download_limit", current->second}};
    } catch (const std::exception&) {
        speed["alt_on"] = nullptr;
        speed["alt_current"] = nullptr;
        speed["current"] = nullptr;
    }
    return speed;
}

void wire_web_extension_routes(WebCommandProcessor& processor,
                               WebRouteDispatcher& dispatcher,
                               const WebRouteDeps& deps) {
    processor.set_domain_command_handler(
        [&deps](const contracts::WebCommand& command) {
            if (torrent_cmds_command_names().count(command.type))
                return execute_torrent_cmds_command(command, deps);
            if (torrent_bulk_command_names().count(command.type))
                return execute_torrent_bulk_command(command, deps);
            if (misc_command_names().count(command.type))
                return execute_misc_command(command, deps);
            if (hr_backup_command_names().count(command.type))
                return execute_hr_backup_command(command, deps);
            if (traffic_monitor_command_names().count(command.type))
                return execute_traffic_monitor_command(command, deps);
            if (transfer_command_names().count(command.type))
                return execute_transfer_command(command, deps);
            return execute_webui_domain_command(command, deps);
        });
    register_torrent_detail_routes(dispatcher);
    register_torrent_cmds_routes(dispatcher);
    register_torrent_bulk_routes(dispatcher);
    register_misc_routes(dispatcher);
    register_hr_backup_routes(dispatcher);
    register_traffic_monitor_routes(dispatcher);
    register_transfer_routes(dispatcher);
    if (deps.web) {
        deps.web->set_extension_handler(
            [&dispatcher](const contracts::HttpRequest& request) {
                return dispatcher.handle(request);
            });
    }
}

int run_app(int argc, char** argv) {
    if (has_version_flag(argc, argv)) {
        std::cout << "auto-qb " << kVersion << "\n";
        return 0;
    }

    CLI::App cli{"auto-qb C++ skeleton"};
    std::string config_path = "config.yml";
    bool dry_run = false;
    bool once = false;
    bool tray_enabled = false;
    int max_ticks = -1;
    cli.add_option("config", config_path, "Path to configuration YAML file");
    cli.add_flag("--dry-run,-n", dry_run, "Dry run");
    cli.add_flag("--once", once, "Run one main tick and exit (skeleton smoke only)");
    cli.add_option("--ticks", max_ticks, "Run at most N main ticks (-1 = until stopped)");
    cli.add_flag("--tray", tray_enabled,
                 "Enable the minimal system tray (Windows; degrades without a desktop)");
    cli.set_version_flag("--version", std::string("auto-qb ") + kVersion);
    try {
        CLI11_PARSE(cli, argc, argv);
    } catch (const CLI::ParseError& e) {
        return cli.exit(e);
    }

    auto error_ring =
        std::make_shared<contracts::ErrorEventRing>(200);
    platform::init_logging("info", error_ring);

    auto loaded = config_runtime::load_config_file(config_path);
    if (!loaded.config) {
        for (const auto& error : loaded.errors) {
            platform::log_error("配置加载失败: " + error);
        }
        if (loaded.errors.empty()) {
            platform::log_error("配置加载失败: 未知配置加载错误");
        }
        if (!loaded.errors.empty()) return report_config_error(loaded);
        std::cerr << "配置错误: 未知配置加载失败\n";
        return 1;
    }

    state_ledger::StateLedger state(loaded.config->runtime->state_file);
    std::string state_error;
    if (!state.load(&state_error)) {
        platform::log_error("状态文件读取失败: " + state_error);
        std::cerr << "配置错误: 状态文件读取失败: " << state_error << "\n";
        return 1;
    }

    std::unique_ptr<notify::NotifyModule> notify;
    std::unique_ptr<notify::NotifyLogBridge> notify_log_bridge;
    std::unique_ptr<webui::WebuiModule> web;
    std::unique_ptr<platform::TrayService> tray;

    // 自有写待回流登记表 + 写动作转发装饰器(类型定义见 recording_writes.hpp);
    // TTL 10s 惰性逐出, 不做快照回流确认; 装饰器转发 WriteActionsPort 全部虚方法。
    OwnWritePending own_writes;

    try {
        warn_insecure_remote_http(*loaded.config->qb);
        qb_client::QbClient qb(*loaded.config->qb);
        qb.authenticate();
        qb.webapi_version();
        torrent_store::TorrentStore store;
        sync_pipeline::StageBoard board;
        sync_pipeline::SyncPipeline sync(qb, store, board);
        write_actions::WriteActions writes(qb, store);
        RecordingWrites recording_writes(writes, own_writes);
        rules::RuleEngine rule_engine(loaded.config, store, recording_writes);
        board.subscribe(rule_engine);
        // Python TrackerModule: torrents_added 阶段按匹配到的 tracker 配置落地单种限速。
        // tracker URLs 现读 qB(对齐 TorrentRecord.tracker_urls 惰性拉取); 瞬时失败
        // 回落主循环已同步的 tracker 字段, 不阻断主循环。
        tracker::TrackerModule tracker(
            loaded.config, store, recording_writes,
            [&qb, &store](const contracts::TorrentId& id) -> std::vector<std::string> {
                try {
                    std::vector<std::string> urls;
                    for (const auto& entry : qb.torrents_trackers(id)) {
                        if (!entry.url.empty()) urls.push_back(entry.url);
                    }
                    if (!urls.empty()) return urls;
                } catch (const std::exception&) {
                }
                const auto snap = store.snapshot();
                const auto ref = snap ? snap->find(id) : nullptr;
                return ref && !ref->tracker.empty()
                           ? std::vector<std::string>{ref->tracker}
                           : std::vector<std::string>{};
            },
            platform::log_info);
        board.subscribe(tracker);

        traffic_monitor::TrafficMonitorModule traffic(
            loaded.config, loaded.config->runtime->data_dir);
        // Python traffic_sample_mod: 持久状态切片 + 启动恢复; 默认内存切片不落盘。
        traffic_monitor::JsonTrafficStateSlice traffic_json_slice(
            traffic_monitor::traffic_state_file(loaded.config->runtime->data_dir));
        traffic.set_state_slice(&traffic_json_slice);
        if (traffic.enabled()) traffic.restore();
        LedgerSpeedCurveSlice speed_state(state);
        speed_policy::SpeedPolicyModule speed_policy(
            loaded.config, traffic, recording_writes, &qb);
        speed_policy.set_state_slice(speed_state);
        speed_policy.set_dry_run(dry_run);
        speed_policy.start();

        LedgerFuseStateSlice fuse_state(state);
        fuse::FuseModule fuse(loaded.config, store, recording_writes);
        fuse.set_state_slice(fuse_state);
        fuse.set_dry_run(dry_run);
        fuse.start();
        board.subscribe(fuse);

        LedgerTransferStateSlice transfer_state(state);
        transfer::TransferModule transfer(
            loaded.config, store, qb, writes,
            [](const contracts::TransferTargetView& target)
                -> std::shared_ptr<transfer::TransferDownloaderPort> {
                if (target.type == "tr") {
                    return std::make_shared<UnsupportedTransferTargetAdapter>("tr");
                }
                return std::make_shared<QbTransferTargetAdapter>(target);
            });
        transfer.set_state_slice(transfer_state);
        transfer.set_dry_run(dry_run);

        // Pre-instantiate the remaining domain modules for upcoming
        // webui-parity route delegation (ARCHITECTURE.md static composition
        // root).  No stage subscriptions are added here: tick order,
        // performance and golden fixtures stay identical to this slice.
        auto live_config = std::make_shared<
            std::atomic<std::shared_ptr<const contracts::ConfigView>>>(loaded.config);
        auto config_provider = [live_config]() { return live_config->load(); };
        // OpsPort 适配器(定义见 qb_ops_port.hpp): 失败一律映射为 false/nullopt, 不外抛。
        QbOpsPort ops_port(qb, loaded.config->runtime->data_dir);
        ops::OpsModule ops(config_provider, store, ops_port);
        LedgerOpsStateSlice ops_state(state);
        ops.set_state_slice(ops_state);
        maintenance::MaintenanceModule maintenance(
            config_provider, qb, store, recording_writes);
        grouping::GroupingModule grouping(
            loaded.config, store, writes, &qb);
        // StageBoard 订阅对齐 Python grouping_mod: transitions(改组)/torrents_added(新种赋组)/
        // removed_scan/post; 模块由主循环相位驱动, Web 线程只读其 const 索引。
        board.subscribe(grouping);
        ops.set_group_providers(
            [&store, &grouping](const std::string& hash) {
                const auto snap = store.snapshot();
                for (const auto& m : snapshot_group_members(*snap, hash, &grouping)) {
                    const auto rec = snap->find(m);
                    if (rec && is_active_download_state(rec->state)) return true;
                }
                return false;
            },
            [&store, &grouping](const std::string& hash) {
                return snapshot_group_members(*store.snapshot(), hash, &grouping);
            },
            [&store, &grouping](const std::string& lhs, const std::string& rhs) {
                return same_group_mapping(*store.snapshot(), lhs, rhs, &grouping);
            });
        // RelocateModule 全参装配: fs 缺省由模块持有的 LocalRelocateFs; transfer/ops 端口
        // 在本构建无可注入的 run_action 实现(TransferModule/OpsModule 不派生对应 port),
        // 模块回退本地 fs 搬移与 fs 清理; grouping 指针用于迁后 regroup。
        // 状态切片接 ledger 持久化(key relocate_state): 变更点 save 落盘, 重启从切片读回。
        LedgerRelocateStateSlice relocate_state(state);
        relocate::RelocateModule relocate(
            loaded.config, store, writes, &qb, nullptr, nullptr, nullptr, &grouping);
        relocate.set_state_slice(relocate_state);
        relocate.set_dry_run(dry_run);
        // open-path 真实执行端口: 平台探测能力; --once 无事件循环/桌面会话, 显式 false。
        LocalOpenPathPort open_path_port(once ? std::optional<bool>(false) : std::nullopt);
        // claim 启动器: resolve tool_exe 同目录/tool_dir 下的平台启动器, 30s 有界前台执行。
        LocalClaimLauncherPort claim_launcher;
        // 批量跳检终态聚合映射: bulk_id ↔ cmd_id, 主循环钩子回写命令注册表。
        SkipBulkTracker skip_bulk_tracker;
        // gtm 来源 agent 真实端口: 状态机(探活/拉起/窗口/退避/五态)由主循环任务线保活;
        // HTTP 线程 request_relaunch 只置 atomic 意图标志, 状态迁移只在任务线线程发生。
        RealTrafficAgentPort traffic_agent([&loaded]() { return *loaded.config; });
        // 生产组合根接线 RuleEngine 端口：checking 走 OpsModule 跳检/全检，
        // move_to / 分组等走已装配的 RelocateModule / GroupingModule。
        RuleCheckingOpsPort rule_ops(qb, ops, store);
        rule_engine.set_ports(make_production_rule_ports(rule_ops, grouping, relocate));
        // G3 订阅泵: 状态机(注册/心跳/注销/重注册/租约兜底)由主循环任务线单写者驱动;
        // HTTP 线程只经 traffic_agent 置 relaunch 意图, 泵节拍消费并转 agent 保活。
        TrafficSubscriptionPump traffic_pump(
            [&traffic_agent](const contracts::ConfigView& c, bool force) {
                return traffic_agent.ensure_running(c, force);
            },
            [&traffic_agent]() { return traffic_agent.consume_relaunch(); },
            TrafficSubscriptionPump::default_call(),
            [](const std::string& p) { return read_token_file(p); });
        // GTM 源刷新生产者: 按 traffic_source.refresh_interval 节流读盘, 发布
        // source/periods/history/caliber 段; 告警段经 agent 可达性感知取 last_spike。
        TrafficSourceRefresh traffic_source_refresh(
            [&loaded]() { return *loaded.config; },
            [](const std::string& provider) -> std::string {
                const auto ep = discover_tool_endpoint(provider, "");
                return ep ? ep->data_dir : std::string();
            },
            &traffic, &traffic_agent,
            []() {
                return std::chrono::duration<double>(
                           std::chrono::steady_clock::now().time_since_epoch())
                    .count();
            });
        relocate.set_group_members_provider(
            [&store, &grouping](const std::string& hash) {
                return snapshot_group_members(*store.snapshot(), hash, &grouping);
            });
        // 保护态探针: 自有写待回流(app 层 TTL 登记表) + relocate 在途 job; 均为只读派生查询。
        ops.set_protection_providers(
            [&own_writes](const std::string& hash) { return own_writes.is_pending(hash); },
            [&relocate](const std::string& hash) { return relocate.job_for_hash(hash).has_value(); });
        // 前置文件检查: qB 拉清单 -> 逐文件核对本地存在与大小; 拉取/比对异常返回错误描述, 不静默放行。
        ops.set_filelist_checker([&qb](const contracts::Torrent& t) -> std::optional<std::string> {
            try {
                const auto files = qb.torrents_files(t.id);
                for (const auto& f : files) {
                    const auto full = std::filesystem::path(t.save_path) / f.name;
                    if (!platform::file_exists(full)) return "文件缺失: " + f.name;
                    std::error_code ec;
                    const auto size = std::filesystem::file_size(full, ec);
                    if (ec) return "无法读取文件: " + f.name;
                    if (size != f.size) return "文件大小不一致: " + f.name;
                }
                return std::nullopt;
            } catch (const std::exception& e) {
                return std::string("获取文件列表失败: ") + e.what();
            }
        });
        hr::HrModule hr(config_provider, loaded.config->runtime->data_dir);
        // HR 取数运行时: 端点 + 发现 + 取数线程 + 状态报告；只写 hr/ 站点目录，
        // 不触碰 state_file / 主循环任务队列（单一写线程假设不变）。
        hr::HrRuntime hr_runtime(config_provider, loaded.config->runtime->data_dir);
        std::string hr_start_error;
        if (!hr_runtime.start(hr_start_error)) {
            throw std::runtime_error("HR 取数通道启动失败: " + hr_start_error);
        }
        struct HrRuntimeStopGuard {
            hr::HrRuntime& runtime;
            ~HrRuntimeStopGuard() { runtime.stop(); }
        } hr_runtime_stop_guard{hr_runtime};
        // B7: HR write-chain seam. The app-layer verdict (evaluate_member_hr,
        // site judgement prioritized) feeds the maintenance gate; excluded status
        // is recomputed inside the module from the rule exclude tables.
        maintenance.set_hr_verdict_provider(
            [&loaded, &hr](const contracts::Torrent& torrent)
                -> std::optional<maintenance::HrWriteVerdict> {
                auto views = hr.site_views();
                const HrMemberVerdict verdict =
                    evaluate_member_hr(torrent, loaded.config->trackers, views.get());
                maintenance::HrWriteVerdict out;
                out.satisfied = verdict.satisfied;
                out.has_judgement = verdict.judged.has_value();
                out.judged_released =
                    out.has_judgement && verdict.judged->identity == hr::HrIdentity::Released;
                out.judged_is_hr = verdict.judged.has_value() && verdict.judged->is_hr();
                return out;
            });
        // HR/标签自动维护定时泵: 主循环 task_line 按 runtime.interval 节流触发, 分批预算,
        // dry-run 零写与四段门禁沿用既有维护链; 泵不新增写路径。
        maintenance::MaintenancePump maintenance_pump(config_provider, store, maintenance);
        // queue_rebuilt 相位 -> 泵节流/游标重置(全局清理按新配置重入队), 对齐 Python 泵重入队。
        maintenance.set_rebuild_hook([&maintenance_pump] { maintenance_pump.note_queue_rebuilt(); });
        // StageBoard 订阅对齐 Python: 新种/移除扫描事件进既有维护链(默认保守零写, 门禁在链内)。
        board.subscribe(maintenance);

        auto traffic_view_json = [&]() -> contracts::WebJson {
            return project_traffic_view(traffic.snapshot(), *loaded.config);
        };

        auto speed_mode = [&]() -> contracts::WebJson {
            const contracts::WebJson tv = traffic_view_json();
            const auto [curve_enabled, target] =
                speed_mode_curve(tv, *loaded.config);

            contracts::WebJson speed;
            speed["curve_enabled"] = curve_enabled;
            speed["curve_target"] = std::move(target);

            speed["current"] = nullptr;
            // ALT-01: read qB's current/alt limits and mode through the
            // injectable seam; all-or-nothing, failures stay null.
            auto qb_speed_port = make_qb_app_web_speed_port(qb);
            return apply_live_alt_speed(std::move(speed), *qb_speed_port);
        };

        // Shows file-list fallback cache: lazily pulls each torrent's relative
        // files from qB on first demand. See ShowsFilesCache for the
        // success/negative-cache TTL and capacity policy. The provider is only
        // consulted for season_pack / unknown members with a non-empty key
        // (see build_shows_view), so network reads stay scoped to releases the
        // name cannot classify; the first /api/state read after sync may
        // therefore trigger on-demand file fetches.
        auto shows_files = std::make_shared<ShowsFilesCache>();
        AppWebReadModelDeps web_deps = make_store_deps(store, sync);
        // B4 分类/标签定义: store/maindata 派生为基底, qB 定义经惰性缓存按需补充;
        // qB 拉取失败回落 store 基底, 异常不落缓存。定义类写命令后经
        // invalidate_definition_caches 清空缓存, 对齐 Python store 惰性缓存语义。
        auto cat_def_cache =
            std::make_shared<LazyDefinitionCache<std::map<std::string, std::string>>>();
        auto tag_def_cache =
            std::make_shared<LazyDefinitionCache<std::vector<std::string>>>();
        web_deps.category_definitions = [&store, cat_def_cache, &qb]() -> contracts::WebJson {
            contracts::WebJson categories = contracts::WebJson::object();
            const std::map<std::string, std::string> paths = store.category_paths();
            for (const std::string& name : store.all_categories()) {
                const auto path = paths.find(name);
                categories[name] = {
                    {"save_path",
                     path == paths.end() ? contracts::WebJson(nullptr)
                                         : contracts::WebJson(path->second)}};
            }
            const std::map<std::string, std::string> empty_cats;
            const auto qb_cats = cat_def_cache->resolve(
                [&qb] { return qb.categories(); }, empty_cats);
            return merge_qb_categories(std::move(categories), qb_cats);
        };
        web_deps.tag_definitions = [&store, tag_def_cache, &qb]() -> contracts::WebJson {
            // all_tags() 返回值是独立临时 set, 先落到局部再迭代, 禁止跨两次调用取 begin/end。
            const std::set<std::string> store_tags = store.all_tags();
            const std::vector<std::string> empty_tags;
            const auto qb_tags = tag_def_cache->resolve(
                [&qb] { return qb.tags(); }, empty_tags);
            return merge_qb_tags(store_tags, qb_tags);
        };
        web_deps.invalidate_definition_caches = [cat_def_cache, tag_def_cache]() {
            cat_def_cache->invalidate();
            tag_def_cache->invalidate();
        };
        // 站点判定视图快照: 读模型每份快照取一次, 每绑定站点文件只读一次(经 HR 模块)。
        web_deps.hr_site_views = [&hr]() { return hr.site_views(); };
        // site_provisional 代际标志同源: 首代 sync 窗口内为 true, 后代恒 false。
        web_deps.site_provisional = [&sync]() { return sync.site_provisional(); };
        // 分组模块索引作为投影组键事实源; 缺位/未分配回落快照近似键。
        web_deps.grouping = &grouping;
        web_deps.files_for_hash = [&qb, shows_files](const std::string& hash)
            -> ShowsFilesResult {
            if (hash.empty()) return {true, {}};
            // 单飞合并: 同 hash 并发首取只拉一次, 等待者复用结果; 失败/空清单落负缓存。
            return shows_files->resolve(hash, [&qb, hash]() -> ShowsFilesResult {
                std::vector<contracts::TorrentFile> files;
                bool failed = false;
                try {
                    files = qb.torrents_files(hash);
                } catch (const std::exception&) {
                    failed = true;
                }
                std::vector<std::string> names;
                names.reserve(files.size());
                for (const auto& file : files) names.push_back(file.name);

                ShowsFilesResult result;
                if (!failed && !names.empty()) {
                    // 非空清单: 成功缓存, 成功 TTL 后重拉。
                    result.pending = false;
                    result.files = std::move(names);
                }
                // 拉取失败 / 空清单: pending 负缓存, TTL 后重试, 不写成永久成功。
                return result;
            });
        };
        // web_deps 随后被 move 进读模型, 先留一份 provider 副本给 web_options seam。
        const auto files_for_hash_provider = web_deps.files_for_hash;
        // Tracker 健康惰性缓存(B1): 投影按状态门控只对活跃/error 桶逐 hash 拉取
        // /trackers, 派生首条错误状态条目原文, 同时供 error_reason 原文分支与
        // site_alert tracker_error 分支; 同 hash 单飞合并, 断连/异常落负缓存 30s 重试。
        // 两层缓存边界: qb_client.trackers_cache_ 为进程内按 id 的无 TTL 缓存, 仅在
        // 种子删除/清理、tracker 增删、文件/重定位写操作后按 id 失效、重启清空; 本层在其上
        // 再加 TTL/负缓存/单飞, 不在请求路径外扩 qb 侧失效策略。
        auto tracker_health = std::make_shared<TrackerHealthCache>();
        auto resolve_health =
            [&qb, tracker_health](const contracts::Torrent& t) -> TrackerHealth {
            if (t.id.empty() || !auto_qb::app::should_observe_tracker_health(t)) return {};
            const auto outcome =
                tracker_health->resolve(t.id, [&qb, &t]() -> TrackerHealthCache::Outcome {
                    std::vector<contracts::TrackerEntry> entries;
                    try {
                        entries = qb.torrents_trackers(t.id);
                    } catch (...) {
                        return TrackerHealthCache::Outcome{{}, true};
                    }
                    const std::string msg = derive_tracker_error_msg(entries);
                    TrackerHealth health;
                    health.error_msg = msg;
                    health.health_msg = msg;
                    return TrackerHealthCache::Outcome{health, false};
                });
            return outcome.health;
        };
        web_deps.tracker_health = resolve_health;
        // Route deps are filled below; the SSE/relocate closures capture this reference
        // and only read it at request time, after the fields are populated.
        WebRouteDeps route_deps;
        // R6b relocate 读侧标注: job 成员命中优先, 未命中回落 foreign notified 账
        // (kind B/mismatch)。闸逐拍实时 —— 热重载经 apply_config_updated_commit 换
        // live_config 与 loaded.config, 不在装配时按值截 enabled; 对齐 Python
        // views.py::_foreign_entry 每次取实时 conf。组级聚合仍为既有 null 遗留。
        const auto relocate_enabled_live = [&route_deps, &loaded]() -> bool {
            const auto cfg =
                route_deps.live_config ? route_deps.live_config->load() : loaded.config;
            return cfg && cfg->relocate.enabled;
        };
        web_deps.relocate_annotation = [&relocate, &relocate_enabled_live](
            const contracts::Torrent& t) -> contracts::WebJson {
            return project_relocate_projection(&relocate, t, relocate_enabled_live());
        };
        web_deps.speed_mode = std::move(speed_mode);
        web_deps.server_state = make_qb_server_state_reader(qb);
        web_deps.traffic_view = traffic_view_json;
        auto web_read_model = create_app_web_read_model(
            config_path, loaded.config, std::move(web_deps));
        webui::WebRuntimeOptions web_options;
        // 模块配置段认领表: 与 Python /api/config/schema levels.claimed_sections 同源,
        // 按装配序聚合各模块 config_claim()（声明单点在模块侧, 本处只接线）。
        web_options.claimed_config_sections = production_claimed_config_sections();
        web_options.error_events = error_ring;
        web_options.traffic_stream_scope_guard =
            make_traffic_stream_scope_guard(route_deps);
        web_options.traffic_stream_sse_handler =
            make_traffic_stream_sse_handler(route_deps);
        web_options.qb_traffic_enabled =
            loaded.config->qb_traffic.has_value() &&
            loaded.config->qb_traffic->enabled;
        web_options.traffic_source_enabled =
            loaded.config->traffic_source.enabled;
        web_options.traffic_source_provider =
            loaded.config->traffic_source.provider;
        web_options.relocate_enabled = loaded.config->relocate.enabled;

        // /api/search typed 行 HR 投影: 复用与 /api/state 成员行/详情同一套
        // evaluate_member_hr + project_hr_fields 口径; webui 模块只回写片段, 不复制判定逻辑。
        web_options.hr_fragment_projection =
            [config = loaded.config, &hr](const contracts::Torrent& torrent) -> contracts::WebJson {
                auto views = hr.site_views();
                const HrMemberVerdict verdict =
                    evaluate_member_hr(torrent, config->trackers, views.get());
                contracts::WebJson fragment;
                project_hr_fields(fragment, verdict);
                return fragment;
            };

        // /api/search typed 行 tracker 健康片段(B1): 复用同一惰性缓存解析器, 派生
        // error_reason 原文与 site_alert tracker_error / no_site_conf 三元组。
        web_options.health_fragment_projection =
            [config = loaded.config, resolve_health](
                const contracts::Torrent& torrent) -> contracts::WebJson {
                const TrackerHealth health = resolve_health(torrent);
                return build_tracker_health_fragment(
                    torrent, config->trackers, &health);
            };

        // /api/search typed 行 relocate 标注(R6b): 与 /api/state 成员行/详情同一解析口径
        // (job 优先 → foreign 回落), webui 模块只回写 relocate 键, 不复制判定/投影语义;
        // 闸同源逐拍实时(relocate_enabled_live)。
        web_options.relocate_fragment_projection =
            [&relocate, &relocate_enabled_live](
                const contracts::Torrent& torrent) -> contracts::WebJson {
            return project_relocate_projection(&relocate, torrent, relocate_enabled_live());
        };

        // /api/search typed 行文件清单(B5): 复用 shows/grouping 侧既有 files_for_hash
        // 60s TTL 缓存(含负缓存/单飞合并), 不在本模块另起同步 qB 链路; 归一化在 webui
        // 匹配侧完成, 拉取失败/空清单回空清单。
        // 边界: Python 在主循环按 SEARCH_INDEX_BUILD_BUDGET 增量建搜索索引; C++ 暂以
        // 单飞 + 每请求取数预算(webui 侧常量)兜底, 主循环索引构建/预取泵留后续批次。
        web_options.search_files_for_hash =
            [files = files_for_hash_provider](const std::string& hash)
            -> std::vector<std::string> {
            if (!files) return {};
            return files(hash).files;
            };
        // /api/search typed 行 site_provisional 同源 sync 首代位。
        web_options.site_provisional_provider = [&sync]() { return sync.site_provisional(); };

        web_options.traffic_history_handler =
            [&traffic](const contracts::HttpRequest&)
                -> contracts::HttpResponse {
                return traffic_history_response(
                    [&traffic] { return traffic.snapshot(); });
            };

        web_options.transfer_state_handler =
            [&transfer](const contracts::HttpRequest&)
                -> contracts::HttpResponse {
                try {
                    const auto state = transfer.state();
                    contracts::WebJson body =
                        contracts::WebJson::parse(
                            transfer::serialize_transfer_state(state));
                    const auto batch = transfer.last_result();
                    return make_json_http_response(
                        200,
                        transfer_state_body(std::move(body), batch));
                } catch (const std::exception& error) {
                    platform::log_error(
                        std::string("transfer state read failed: ") +
                        contracts::ErrorEventRing::sanitize(error.what()));
                    contracts::WebJson body;
                    body["ok"] = false;
                    body["error"] =
                        "transfer state is temporarily unavailable";
                    body["code"] = "transfer_state_read_failed";
                    return make_json_http_response(500, std::move(body));
                }
            };

        web_options.transfer_batches_handler =
            [&transfer](const contracts::HttpRequest&)
                -> contracts::HttpResponse {
                try {
                    const auto batch = transfer.last_result();
                    return make_json_http_response(
                        200, transfer_batches_body(batch));
                } catch (const std::exception& error) {
                    platform::log_error(
                        std::string("transfer batches read failed: ") +
                        contracts::ErrorEventRing::sanitize(error.what()));
                    contracts::WebJson body;
                    body["ok"] = false;
                    body["error"] =
                        "transfer batches are temporarily unavailable";
                    body["code"] = "transfer_batch_read_failed";
                    return make_json_http_response(500, std::move(body));
                }
            };
        if (const char* static_dir = std::getenv("AQB_WEB_STATIC_DIR")) {
            web_options.static_dir = static_dir;
        }
#ifdef AQB_WEB_STATIC_DIR
        else {
            web_options.static_dir = AQB_WEB_STATIC_DIR;
        }
#endif
        const contracts::WebJson& loaded_config_section =
            config_section(loaded.document);
        if (loaded_config_section.contains("logging") &&
            loaded_config_section.at("logging").is_object()) {
            const auto& logging =
                loaded_config_section.at("logging");
            if (logging.contains("file") &&
                logging.at("file").is_string()) {
                web_options.log_file_path =
                    logging.at("file").get<std::string>();
            }
            if (logging.contains("format") &&
                logging.at("format").is_string()) {
                web_options.log_format =
                    logging.at("format").get<std::string>();
            }
        }
        web = std::make_unique<webui::WebuiModule>(
            loaded.config->web,
            web_read_model,
            nullptr,
            web_options,
            [](const std::string& host, int port) {
                return std::make_unique<platform::HttpServer>(host, port);
            });
        web->set_config_view(loaded.config);

        notify = std::make_unique<notify::NotifyModule>(loaded.config->notify);
        try {
            notify->start(dry_run);
        } catch (const std::exception& error) {
            platform::log_warn(std::string("通知模块启动失败，已降级为不发送通知: ") +
                               error.what());
        }
        // Python parity: NotifyHandler is a logging.Handler on the "auto_qb"
        // logger, so WARN/ERROR logs reach desktop notifications through
        // dispatch_log.  Destroy the bridge before notify->stop().
        notify_log_bridge = std::make_unique<notify::NotifyLogBridge>(*notify);

        // Wire the extension route bridge BEFORE starting the HTTP thread:
        // options_.extension_handler is read unlocked by HTTP workers, so
        // publishing it after start() would race and leave a 501 window.
        runtime::Runtime runtime(loaded.config, sync, state);
        // gtm agent 保活节拍: 未就绪 ~3s 一轮(对齐 tool_client._NOT_READY_POLL_S),
        // 自带节流不每 tick 打 HTTP; --once 无事件循环不投递异步拉起。
        runtime.hooks().task_line = [&speed_policy, &rule_engine, &ops, &maintenance_pump, &relocate,
                                     &traffic_pump, &traffic_source_refresh, &traffic, &qb,
                                     loaded, once, dry_run]() {
            // Python traffic_sample_mod: 时钟线钩子按生效间隔自持到期判定, 只读内存
            // server_state, 零新增 qB 请求; 未启用时 due() 恒 false。
            const double traffic_now =
                std::chrono::duration<double>(
                    std::chrono::system_clock::now().time_since_epoch())
                    .count();
            if (traffic.due(traffic_now)) {
                const auto observed = traffic_monitor::parse_server_state(qb.server_state());
                traffic.observe_limit(observed, traffic_now, dry_run);
                const auto sampled = traffic.sample(traffic_now, observed, dry_run);
                // build_snapshot 遍历全部样本: 仅首样与 flush 时发布, 避免每 tick O(N)。
                if (sampled.accepted() && (sampled.persisted || !traffic.snapshot().has_value())) {
                    traffic.publish_source(traffic.build_snapshot(traffic_now));
                }
            }
            speed_policy.run(0.0, dry_run);
            // interval 规则任务在 main_tick 任务线按预算驱动（对齐 Python task_line -> run_due）。
            rule_engine.run_interval_tasks(dry_run);
            // HR/标签维护定时泵: 自带 interval 节流与分批预算, 未到点直接返回。
            maintenance_pump.tick(dry_run);
            // 跳检相位机微步推进挂主循环任务线: 命令提交只做前置与建 job, 相位阶段由
            // 主循环按预算调度, 不在命令/请求线程内阻塞等待整段相位完成。
            ops.advance_due(50.0, 20);
            ops.prune_bulks();
            // relocate 停滞收尾: 主循环每拍推进超窗在途 job 到终态(缝合同 Python daemon watcher)。
            relocate.finalize_pending();
            // relocate foreign 外部种子探测: 主循环线程记账(场景 A 纳入 / B 告警呈现后置);
            // 配置闸关 / dry_run 零动作零账。
            relocate.scan_foreign();
            // G3 订阅泵一轮: 自带节拍节流(未就绪 3s / 心跳周期); --once 无事件循环不投递。
            traffic_pump.tick(*loaded.config, once);
            // GTM 源刷新一轮: 自带 refresh_interval 节流; --once 不跑定时刷新。
            traffic_source_refresh.tick(
                std::chrono::duration<double>(
                    std::chrono::steady_clock::now().time_since_epoch())
                    .count(),
                once);
        };

        WebCommandProcessor command_processor(
            loaded.config, notify.get(), web.get(),
            config_path, loaded.config->runtime->data_dir);
        // Extension route base (S3): HTTP threads submit writes to the command
        // queue and wake the main loop; only the main loop mutates domain state.
        route_deps.qb = &qb;
        route_deps.store = &store;
        route_deps.sync = &sync;
        route_deps.writes = &recording_writes;
        route_deps.ops = &ops;
        route_deps.grouping = &grouping;
        route_deps.web = web.get();
        route_deps.hr = &hr;
        route_deps.hr_runtime = &hr_runtime;
        route_deps.transfer = &transfer;
        route_deps.relocate = &relocate;
        route_deps.open_path = &open_path_port;
        route_deps.claim_launcher = &claim_launcher;
        route_deps.skip_bulk_tracker = &skip_bulk_tracker;
        route_deps.traffic_agent = &traffic_agent;
        route_deps.maintenance_pump_status = [&maintenance_pump] {
            const auto s = maintenance_pump.status();
            return contracts::WebJson{{"last_run_at", s.last_run_at},
                                      {"last_duration_ms", s.last_duration_ms},
                                      {"evaluated", static_cast<std::int64_t>(s.evaluated)},
                                      {"acted", static_cast<std::int64_t>(s.acted)},
                                      {"skipped", static_cast<std::int64_t>(s.skipped)},
                                      {"global_tasks", static_cast<std::int64_t>(s.global_tasks)},
                                      {"cleaned", static_cast<std::int64_t>(s.cleaned)},
                                      {"last_reason", s.last_reason},
                                      {"running", s.running}};
        };
        route_deps.processor = &command_processor;
        route_deps.invalidate_definition_caches =
            [cat_def_cache, tag_def_cache]() {
                cat_def_cache->invalidate();
                tag_def_cache->invalidate();
            };
        route_deps.config_path = config_path;
        route_deps.backup_dir = loaded.config->runtime->data_dir;
        route_deps.config = loaded.config;
        route_deps.live_config = live_config;
        // gtm 工具桥: 现读发现指针、按 provider 选目录转发, 指针未就绪时闭包回空响应(路由收口 502)。
        route_deps.tool_call = make_tool_bridge_call(
            [live_config = route_deps.live_config, config = route_deps.config]() -> std::string {
                const auto current = live_config ? live_config->load() : config;
                return current ? current->traffic_source.provider : std::string("traffic_monitor");
            });
        route_deps.monotonic_now = [] {
            return std::chrono::duration<double>(
                       std::chrono::steady_clock::now().time_since_epoch())
                .count();
        };
        // --once runs one tick without loop_.run(), so posted drains would
        // never execute; an empty runtime_post fails writes fast with 503
        // command_bridge_unavailable instead of waiting for a 504 timeout.
        if (!once) {
            route_deps.runtime_post = [&runtime, &web, &command_processor] {
                runtime.post([&web, &command_processor] {
                    drain_web_commands(*web, command_processor);
                });
            };
        }
        WebRouteDispatcher route_dispatcher(route_deps);
        wire_web_extension_routes(command_processor, route_dispatcher, route_deps);
        command_processor.set_config_updated_callback(
            [&loaded, &web, &web_read_model, &route_deps, &runtime, &board, &hr_runtime, &tracker](
                const std::shared_ptr<const contracts::ConfigView>& updated) {
                apply_config_updated_commit(
                    loaded.config, updated, route_deps.live_config.get(), web.get(),
                    web_read_model.get(), board,
                    [&runtime](std::function<void()> fn) { runtime.post(std::move(fn)); });
                tracker.set_config(updated);
                std::string hr_apply_error;
                if (!hr_runtime.apply(hr_apply_error)) {
                    platform::log_error("HR 取数通道热更新失败: " + hr_apply_error);
                }
            });
        web->set_config_preview_handler(
            [&command_processor](
                const contracts::HttpRequest& request) {
                contracts::WebJson request_body;
                try {
                    request_body =
                        contracts::WebJson::parse(request.body);
                } catch (const std::exception&) {
                    contracts::WebJson error;
                    error["ok"] = false;
                    error["error"] = "请求体必须是合法 JSON 对象";
                    error["code"] = "invalid_json";
                    contracts::HttpResponse response;
                    response.status = 400;
                    response.content_type =
                        "application/json; charset=utf-8";
                    response.body = error.dump();
                    return response;
                }

                const auto result =
                    command_processor.preview_config(request_body);
                contracts::HttpResponse response;
                response.status = result.http_status;
                response.content_type =
                    "application/json; charset=utf-8";
                response.body = result.result.dump();
                return response;
            });

        const webui::WebStartResult web_start = web->start(dry_run);
        if (!web_start.ok) {
            platform::log_error("WebUI 启动失败: " + web_start.error);
            std::cerr << "WebUI 启动失败: " << web_start.error << "\n";
            return 1;
        }
        if (web_start.ok && web_start.port > 0) {
            platform::log_info("WebUI 监听 http://" +
                                loaded.config->web.host + ":" +
                                std::to_string(web_start.port));
        }

        if (platform::tray_should_start(tray_enabled, once)) {
            platform::TrayState tray_state;
            tray_state.tooltip = std::string("auto-qb ") + kVersion;
            tray_state.icon_path =
#ifdef AQB_TRAY_ICON
                AQB_TRAY_ICON;
#else
                "";
#endif
            if (const char* icon_path = std::getenv("AQB_TRAY_ICON")) {
                tray_state.icon_path = icon_path;
            }
            tray_state.notifications_enabled =
                notify->enabled_state().value_or(false);
            tray = std::make_unique<platform::TrayService>(
                std::move(tray_state), platform::make_tray_backend());
            if (!tray->start()) {
                platform::log_warn(
                    "系统托盘不可用或已有实例运行，已降级为无托盘常驻模式");
            }
        }

        runtime.hooks().command_line = [&]() {
            drain_web_commands(*web, command_processor);
            // open_path 遗留终态排空: 逐条投影进命令注册表(对齐 Python open_path_results
            // drain -> set_result), 注册表缺该 id 时 complete 直接落终态。
            if (route_deps.open_path) {
                route_deps.open_path->drain_open_results(
                    [&](const std::string& id, const contracts::WebJson& result, const std::string& error) {
                        if (web) web->commands().complete(id, result, error);
                    });
            }
            // 批量跳检终态聚合: 落定的 bulk 聚合回执回写对应命令, 映射随回收。
            if (route_deps.skip_bulk_tracker) {
                route_deps.skip_bulk_tracker->poll_and_complete(
                    ops, [&](const std::string& id, const contracts::WebJson& result,
                             const std::string& error) {
                        if (web) web->commands().complete(id, result, error);
                    });
            }
            if (!tray) return;
            platform::TrayEventActions actions;
            actions.set_notifications_enabled =
                [notify = notify.get()](bool wanted) {
                    platform::TrayNotificationSwitchResult mapped;
                    try {
                        const notify::NotifyApplyResult result =
                            notify->try_set_enabled(wanted);
                        mapped.ok = result.ok;
                        mapped.error = result.error;
                        mapped.enabled =
                            notify->enabled_state().value_or(wanted);
                    } catch (const std::exception& error) {
                        mapped.ok = false;
                        mapped.error = error.what();
                    } catch (...) {
                        mapped.ok = false;
                        mapped.error = "通知开关切换失败";
                    }
                    if (!mapped.ok) {
                        platform::log_warn("通知开关切换失败: " +
                                           mapped.error);
                    }
                    return mapped;
                };
            actions.current_notifications_enabled = [notify = notify.get()] {
                return notify->enabled_state().value_or(false);
            };
            actions.request_exit = [&runtime] { runtime.stop(); };
            tray->drain([&](platform::TrayEvent event) {
                const bool handled = platform::handle_tray_event(
                    *tray, event, actions,
                    std::string("auto-qb ") + kVersion);
                if (event == platform::TrayEvent::ToggleNotifications &&
                    !handled) {
                    platform::log_warn("通知开关切换失败");
                }
            });
        };

        runtime.run(once ? 1 : max_ticks, dry_run);
        if (traffic.enabled()) {
            // Python traffic_sample_mod.stop(): 优雅退出全量 flush + 快照发布。
            const double traffic_now =
                std::chrono::duration<double>(
                    std::chrono::system_clock::now().time_since_epoch())
                    .count();
            traffic.flush(traffic_now, dry_run);
            traffic.publish_source(traffic.build_snapshot(traffic_now));
        }
        if (tray) tray->stop();
        web->stop();
        notify_log_bridge.reset();
        notify->stop();
        state.data()["last_rid"] = sync.rid();
        state.data()["skeleton_ticks"] = runtime.ticks();
        state.save();
        platform::log_info("auto-qb skeleton tick complete, rid=" + std::to_string(sync.rid()) +
                           " torrents=" + std::to_string(store.snapshot()->size()));
    } catch (const std::exception& e) {
        if (tray) tray->stop();
        if (web) web->stop();
        notify_log_bridge.reset();
        if (notify) notify->stop();
        platform::log_error(std::string("运行失败: ") + e.what());
        std::cerr << "运行失败: " << e.what() << "\n";
        return 1;
    }
    return 0;
}

}  // namespace auto_qb::app