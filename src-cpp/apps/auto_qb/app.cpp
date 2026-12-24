#include "app.hpp"

#include <CLI/CLI.hpp>

#include <algorithm>
#include <iostream>
#include <memory>
#include <string>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/fuse/module.hpp"
#include "auto_qb/platform/logging.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/speed_policy/module.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/transfer/module.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/traffic_monitor/module.hpp"
#include "auto_qb/version.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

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

    void set(speed_policy::SpeedCurveState value) override {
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

    void set(fuse::FuseState value) override {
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

    void set(transfer::TransferState value) override {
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

}  // namespace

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

int run_app(int argc, char** argv) {
    if (has_version_flag(argc, argv)) {
        std::cout << "auto-qb " << kVersion << "\n";
        return 0;
    }

    CLI::App cli{"auto-qb C++ skeleton"};
    std::string config_path = "config.yml";
    bool dry_run = false;
    bool once = false;
    cli.add_option("config", config_path, "Path to configuration YAML file");
    cli.add_flag("--dry-run,-n", dry_run, "Dry run");
    cli.add_flag("--once", once, "Run one main tick and exit (skeleton smoke only)");
    cli.set_version_flag("--version", std::string("auto-qb ") + kVersion);
    try {
        CLI11_PARSE(cli, argc, argv);
    } catch (const CLI::ParseError& e) {
        return cli.exit(e);
    }

    auto loaded = config_runtime::load_config_file(config_path);
    if (!loaded.config) {
        if (!loaded.errors.empty()) return report_config_error(loaded);
        std::cerr << "配置错误: 未知配置加载失败\n";
        return 1;
    }
    platform::init_logging("info");

    state_ledger::StateLedger state(loaded.config->runtime->state_file);
    std::string state_error;
    if (!state.load(&state_error)) {
        std::cerr << "配置错误: 状态文件读取失败: " << state_error << "\n";
        return 1;
    }

    try {
        warn_insecure_remote_http(*loaded.config->qb);
        qb_client::QbClient qb(*loaded.config->qb);
        qb.authenticate();
        qb.webapi_version();
        torrent_store::TorrentStore store;
        sync_pipeline::StageBoard board;
        sync_pipeline::SyncPipeline sync(qb, store, board);
        write_actions::WriteActions writes(qb, store);
        rules::RuleEngine rule_engine(loaded.config, store, writes);
        board.subscribe(rule_engine);

        traffic_monitor::TrafficMonitorModule traffic(
            loaded.config, loaded.config->runtime->data_dir);
        LedgerSpeedCurveSlice speed_state(state);
        speed_policy::SpeedPolicyModule speed_policy(
            loaded.config, traffic, writes, &qb);
        speed_policy.set_state_slice(speed_state);
        speed_policy.set_dry_run(dry_run);
        speed_policy.start();

        LedgerFuseStateSlice fuse_state(state);
        fuse::FuseModule fuse(loaded.config, store, writes);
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

        runtime::Runtime runtime(loaded.config, sync, state);
        runtime.hooks().task_line = [&speed_policy, dry_run]() {
            speed_policy.run(0.0, dry_run);
        };
        runtime.run(once ? 1 : -1, dry_run);
        state.data()["last_rid"] = sync.rid();
        state.data()["skeleton_ticks"] = runtime.ticks();
        state.save();
        platform::log_info("auto-qb skeleton tick complete, rid=" + std::to_string(sync.rid()) +
                           " torrents=" + std::to_string(store.snapshot()->size()));
    } catch (const std::exception& e) {
        std::cerr << "运行失败: " << e.what() << "\n";
        return 1;
    }
    return 0;
}

}  // namespace auto_qb::app