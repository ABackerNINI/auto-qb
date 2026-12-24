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

std::unique_ptr<speed_policy::SpeedCurveStateSlice> make_speed_curve_slice(
    state_ledger::StateLedger& ledger) {
    return std::make_unique<LedgerSpeedCurveSlice>(ledger);
}

std::unique_ptr<fuse::FuseStateSlice> make_fuse_state_slice(
    state_ledger::StateLedger& ledger) {
    return std::make_unique<LedgerFuseStateSlice>(ledger);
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