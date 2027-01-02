#pragma once

#include <functional>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "traffic_history_curves.hpp"
#include "web_routes.hpp"

namespace auto_qb::app {

// 工具历史流量文件名(跨包契约, 对齐 Python paths.py DAT_FILE_NAME / CPP_DAT_FILE_NAME)。
constexpr const char* kHistoryDatFileName = "history_traffic.dat";
constexpr const char* kHistoryTsvFileName = "history_traffic.tsv";

// 取当前工具发现指针的数据目录(无指针 -> 空串); 生产装配由 agent 侧提供, 测试可注入。
using EndpointDirProvider = std::function<std::string(const std::string& provider)>;

// 「今日」ISO 日期提供源: 必须是 wall clock(对齐 Python date.today(), 本地时区), 与节流用的
// 单调钟是两个独立时间源 —— 节流 uptime 秒不能当 epoch 走 localtime。测试可注入固定日期。
using DateProvider = std::function<std::string()>;

// 按 provider/总开关解析当前生效来源的历史文件路径(对齐 Python paths.dat_path):
//   disabled -> ""; global_traffic_monitor -> data_dir/history_traffic.dat;
//   global_traffic_monitor_cpp -> data_dir/history_traffic.tsv;
//   traffic_monitor -> traffic_monitor.dat_path。
std::string resolve_dat_path(const contracts::ConfigView& cfg, const EndpointDirProvider& endpoint_dir);

// 来源身份指纹(对齐 Python paths.source_signature): 只取配置事实 (enabled, provider, caliber,
// traffic_monitor.dat_path), 不含运行期解析路径; 指纹变化即下一轮 tick 立即刷新, 不等 interval。
std::string source_signature(const contracts::ConfigView& cfg);

// 取不到路径时的人读原因(对齐 Python paths.unavailable_reason, 按 provider 分支)。
std::string source_unavailable_reason(const contracts::ConfigView& cfg);

// 由日行序列构建来源段快照视图(纯逻辑, 不触 IO/网络)。ok 分支才装 caliber 束;
// stale/off  caliber 置 null。day/month 累计按 caliber 聚合; history 逐日 date/up/down。
contracts::TrafficSnapshotView build_source_view(
    const std::vector<DayRow>& rows, const std::string& today_iso, const std::string& caliber,
    const std::string& source_state, const std::string& reason_code, const std::string& reason_text,
    const std::string& state_date);

// GTM 源刷新生产者(对齐 Python traffic_snapshot_mod): 按 refresh_interval 节流读盘,
// 发布 source/periods/history/caliber 段; 异常段经 agent 可达性感知取 last_spike。
// 单写者线程调用(主循环 task_line); HTTP 线程不直接进入。
class TrafficSourceRefresh {
public:
    using ConfigProvider = std::function<contracts::ConfigView()>;
    using Clock = std::function<double()>;

    TrafficSourceRefresh(ConfigProvider config_provider,
                         EndpointDirProvider endpoint_dir,
                         contracts::TrafficSnapshotPort* snapshot_port,
                         TrafficAgentPort* agent_port, Clock clock,
                         DateProvider date_provider = {});

    // 一轮刷新(自带 interval 节流; once=true 不跑定时刷新; 指纹变化越过 interval 也立即刷新)。
    void tick(double now, bool once);

    // 测试接缝: 直接跑一轮不节流(供单元断言各源态/异常态)。
    void refresh_now(const contracts::ConfigView& cfg);

private:
    void publish_off(const contracts::ConfigView& cfg);
    void refresh_anomaly(const contracts::ConfigView& cfg);

    ConfigProvider config_provider_;
    EndpointDirProvider endpoint_dir_;
    contracts::TrafficSnapshotPort* snapshot_port_;
    TrafficAgentPort* agent_port_;
    Clock clock_;
    DateProvider date_provider_;
    double last_run_ = 0.0;
    bool have_last_run_ = false;
    std::string last_signature_;
    bool have_signature_ = false;
    // 每日高水位钳制(内存, 不落盘): date -> 已发布 day 行累计, 回退不刷回。
    std::map<std::string, std::pair<std::int64_t, std::int64_t>> high_water_;
};

}  // namespace auto_qb::app
