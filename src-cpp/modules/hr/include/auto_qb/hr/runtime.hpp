#pragma once

#include <atomic>
#include <condition_variable>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/hr/channel.hpp"
#include "auto_qb/hr/module.hpp"

namespace auto_qb::hr {

struct HrSiteRunReport {
    std::string site;
    std::string action;  // refreshed / partial / waiting / reused / error / no-channel / skipped
    std::string reason;
    int pages = 0;
    int entries = 0;
    int releases_signed = 0;
    double elapsed_s = 0.0;
    double ts = 0.0;
    bool force = false;

    Json to_json() const;
};

struct HrRuntimeStatus {
    bool enabled = false;
    bool worker_running = false;
    bool fetch_enabled = false;
    double poll_interval = 60.0;
    HrChannelStatus channel;
    double last_run_ts = 0.0;
    int rounds = 0;
    std::vector<HrSiteRunReport> last_results;
    std::string note;

    Json to_json() const;
};

// HR 取数运行时门面：端点 + 发现 + 取数线程 + 状态报告，生命周期不进主循环。
// 线程边界：端点线程只入队/置一次性 force 旗标；取数线程独占 hr/ 站点文件写；
// 主循环只读站点文件与 runtime status。
class HrRuntime {
public:
    using ConfigProvider = HrModule::ConfigProvider;
    using Clock = std::function<double()>;

    explicit HrRuntime(ConfigProvider config, std::string data_dir = "", Clock clock = {});
    ~HrRuntime();

    HrRuntime(const HrRuntime&) = delete;
    HrRuntime& operator=(const HrRuntime&) = delete;

    // 启用且 channel.enabled 时启动端点/发现与取数线程；未启用直接返回 true（零线程）。
    // 端口被占等绑定失败通过 error 返回 false（fail-fast，不静默降级）。
    bool start(std::string& error);
    void stop();
    // 配置热更新后重算身份/白名单/端点与线程；身份或开关变化时重启受影响面。
    bool apply(std::string& error);
    bool running() const { return worker_running_.load(); }

    // 非阻塞唤醒取数线程立即检查一轮（主循环绝不等它）。
    void wake();

    // 登记「立即拉取」并唤醒；sites 为空 = 全部可取数站点。返回实际受理站点。
    std::vector<std::string> request_refresh(const std::vector<std::string>& sites = {});

    HrRuntimeStatus status() const;

    // 直接跑一轮（生产线程与单测共用同一入口）；线程安全，串行执行。
    std::vector<HrSiteRunReport> run_once(bool force = false);

private:
    void loop();
    std::vector<std::string> fetchable_sites(const contracts::HrCheckConfigView& cfg) const;
    HrSiteRunReport run_site(const std::string& site, const contracts::HrCheckConfigView& cfg,
                             const contracts::HrSiteCheckConfigView& site_conf, bool force);
    std::string base_dir(const contracts::HrCheckConfigView& cfg) const;
    HrRuntimeStatus build_status(const contracts::HrCheckConfigView& cfg) const;

    ConfigProvider config_;
    std::string data_dir_;
    Clock clock_;
    std::string instance_id_;
    std::string instance_name_;
    std::string token_;
    std::string writer_instance_;
    std::string applied_signature_;

    std::unique_ptr<HrTaskQueue> queue_;
    std::unique_ptr<HrUrlPolicy> url_policy_;
    std::unique_ptr<HrChannelFetcher> fetcher_;
    std::unique_ptr<HrChannelServer> channel_;
    std::unique_ptr<HrDiscoveryServer> discovery_;

    std::atomic<bool> enabled_{false};
    std::atomic<bool> fetch_enabled_{false};
    std::atomic<bool> worker_running_{false};
    std::atomic<bool> stop_requested_{false};
    std::atomic<int> rounds_{0};
    std::atomic<double> last_run_ts_{0.0};
    std::atomic<double> poll_interval_{60.0};

    std::thread thread_;
    mutable std::mutex run_mutex_;
    mutable std::mutex mutex_;
    std::condition_variable cv_;
    std::set<std::string> force_sites_;
    bool force_all_ = false;
    std::vector<HrSiteRunReport> last_results_;
};

}  // namespace auto_qb::hr
