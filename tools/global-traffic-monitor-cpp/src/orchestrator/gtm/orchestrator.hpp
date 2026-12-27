// 编排层核心(3a 纯逻辑 + 3b 注入替身): 采样循环、存储与状态、控制面动作、通知派发、指针与自启。
#pragma once

#include <atomic>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <nlohmann/json.hpp>

#include "gtm/config.hpp"
#include "gtm/day_series.hpp"
#include "gtm/notify_event.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/sampler.hpp"
#include "gtm/state.hpp"
#include "gtm/orch_platform.hpp"

namespace gtm::orch {

struct ControlResponse {
    int status = 200;
    nlohmann::json body = nlohmann::json::object();
};

class ControlApi {
public:
    virtual ~ControlApi() = default;
    virtual ControlResponse status() = 0;
    virtual ControlResponse put_config(const nlohmann::json& body) = 0;
    virtual ControlResponse subscribe(const nlohmann::json& body) = 0;
    virtual ControlResponse heartbeat(const nlohmann::json& body) = 0;
    virtual ControlResponse unsubscribe(const nlohmann::json& body) = 0;
    virtual ControlResponse autostart(const nlohmann::json& body) = 0;
    virtual ControlResponse shutdown() = 0;
    virtual ControlResponse collector_action(const nlohmann::json& body) = 0;
    virtual ControlResponse import_rows(const nlohmann::json& body) = 0;
    virtual void prune_leases() = 0;
};

class OrchestratorCore final : public ControlApi {
public:
    OrchestratorCore(OrchestratorPaths paths, OrchestratorDeps deps);
    ~OrchestratorCore() override;

    // 启动前置: 单实例锁、config/state/日序列加载(高 schema 拒绝)、token 原子生成、静默推送内网表。
    bool initialize(std::string& error);
    void set_http_port(int port);
    void write_endpoint();
    void patch_endpoint_autostart();
    void remove_endpoint();

    // 一个采样窗口: 采样 + 日序列节流落盘 + state 原子写 + 阈值通知。
    SampleOutcome sample_once();
    void forced_flush();
    void close();

    void request_stop() { stop_requested_.store(true); }
    [[nodiscard]] bool stop_requested() const { return stop_requested_.load(); }
    [[nodiscard]] const std::string& token() const { return token_; }
    [[nodiscard]] int port() const { return port_; }
    [[nodiscard]] const OrchestratorPaths& paths() const { return paths_; }
    [[nodiscard]] Config config() const;
    [[nodiscard]] State state() const;

    // ControlApi
    ControlResponse status() override;
    ControlResponse put_config(const nlohmann::json& body) override;
    ControlResponse subscribe(const nlohmann::json& body) override;
    ControlResponse heartbeat(const nlohmann::json& body) override;
    ControlResponse unsubscribe(const nlohmann::json& body) override;
    ControlResponse autostart(const nlohmann::json& body) override;
    ControlResponse shutdown() override;
    ControlResponse collector_action(const nlohmann::json& body) override;
    ControlResponse import_rows(const nlohmann::json& body) override;
    void prune_leases() override;

private:
    OrchestratorPaths paths_;
    OrchestratorDeps deps_;
    mutable std::mutex mutex_;
    Config config_;
    State state_;
    DaySeries series_;
    FlushPolicy flush_policy_;
    NotifyGate notify_gate_;
    std::unique_ptr<Sampler> sampler_;
    std::string token_;
    std::string started_at_;
    double started_epoch_ = 0.0;
    std::string autostart_error_;
    int port_ = 0;
    std::atomic<bool> stop_requested_{false};
    std::atomic<bool> closing_{false};
    bool initialized_ = false;
    bool lock_acquired_ = false;
    void release_lock_once();
    std::mutex collector_thread_mutex_;
    std::thread collector_thread_;
    std::vector<Cidr> on_link_prefixes_;
    std::uint64_t last_flush_total_ = 0;

    void log(const std::string& level, const std::string& message) const;
    bool load_token(std::string& error);
    bool load_persisted(std::string& error);
    bool save_config_locked(std::string& error);
    bool save_config_locked(const Config& config, std::string& error);
    void push_lan_table_locked();
    [[nodiscard]] LanTablePayload lan_table_payload_locked() const;
    void persist_state_locked();
    [[nodiscard]] nlohmann::json endpoint_json_locked() const;
    [[nodiscard]] nlohmann::json status_locked();
    void dispatch_collector_action(std::string action);
    void dispatch_notify(const nlohmann::json& event, double timeout_s);
    [[nodiscard]] CollectorQuery query_collector();
    [[nodiscard]] NicCounters read_nic();
};

}  // namespace gtm::orch
