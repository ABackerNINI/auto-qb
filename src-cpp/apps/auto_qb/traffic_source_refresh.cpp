#include "traffic_source_refresh.hpp"

#include <ctime>
#include <filesystem>
#include <utility>

#include "traffic_source_reader.hpp"

namespace auto_qb::app {

namespace {

std::string local_today_iso(double epoch_seconds) {
    const std::time_t t = static_cast<std::time_t>(epoch_seconds);
    std::tm tm{};
#if defined(_WIN32)
    localtime_s(&tm, &t);
#else
    localtime_r(&tm, &t);
#endif
    char buf[16];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday);
    return buf;
}

std::string trim_copy(const std::string& s) {
    size_t a = s.find_first_not_of(" \t\r\n");
    if (a == std::string::npos) return "";
    size_t b = s.find_last_not_of(" \t\r\n");
    return s.substr(a, b - a + 1);
}

// 默认「今日」源: wall clock(本地时区) -> ISO 日期, 对齐 Python date.today()。
std::string default_today_iso() {
    return local_today_iso(static_cast<double>(std::time(nullptr)));
}

}  // namespace

std::string resolve_dat_path(const contracts::ConfigView& cfg, const EndpointDirProvider& endpoint_dir) {
    if (!cfg.traffic_source.enabled) return "";
    const std::string provider = trim_copy(cfg.traffic_source.provider);
    if (provider == "global_traffic_monitor") {
        const std::string dir = endpoint_dir ? endpoint_dir(provider) : "";
        if (dir.empty()) return "";
        return (std::filesystem::path(dir) / kHistoryDatFileName).string();
    }
    if (provider == "global_traffic_monitor_cpp") {
        const std::string dir = endpoint_dir ? endpoint_dir(provider) : "";
        if (dir.empty()) return "";
        return (std::filesystem::path(dir) / kHistoryTsvFileName).string();
    }
    return trim_copy(cfg.traffic_source.traffic_monitor.dat_path);
}

std::string source_signature(const contracts::ConfigView& cfg) {
    const auto& ts = cfg.traffic_source;
    std::string caliber = trim_copy(ts.caliber);
    if (caliber.empty()) caliber = "wan";  // 缺省口径回落 wan(对齐 Python caliber(config))。
    return std::string(ts.enabled ? "1" : "0") + "|" + trim_copy(ts.provider) + "|" +
           caliber + "|" + trim_copy(ts.traffic_monitor.dat_path);
}

std::string source_unavailable_reason(const contracts::ConfigView& cfg) {
    if (!cfg.traffic_source.enabled) {
        return "流量来源已关闭: config.traffic_source.enabled=false —— 曲线/规则表达式/工具订阅"
               "已停止取数; 到设置页「流量与限速」→「数据来源」重新启用总开关即可恢复";
    }
    const std::string provider = trim_copy(cfg.traffic_source.provider);
    if (provider == "global_traffic_monitor") {
        return "数据源不可得: 全局流量监视器未在运行(发现指针 endpoint.json 缺失或未报出数据目录), "
               "取不到 history_traffic.dat 路径 —— 到设置页「流量与限速」→「数据来源」看工具状态, 或点「立即拉起」";
    }
    if (provider == "global_traffic_monitor_cpp") {
        return "数据源不可得: gtm-c++ 未在运行(指针 %LOCALAPPDATA%/global-traffic-monitor-cpp/endpoint.json "
               "缺失或未报出数据目录), 取不到 history_traffic.tsv 路径 —— 到设置页「流量与限速」→「数据来源」"
               "看工具状态, 或点「立即拉起」(非 Windows 上该来源按未安装降级)";
    }
    return "数据源未配置: 需要 config.traffic_source.traffic_monitor.dat_path";
}

contracts::TrafficSnapshotView build_source_view(
    const std::vector<DayRow>& rows, const std::string& today_iso, const std::string& caliber,
    const std::string& source_state, const std::string& reason_code, const std::string& reason_text,
    const std::string& state_date) {
    contracts::TrafficSnapshotView view;
    // Python _publish 每条都盖 date = 当日 ISO, 不按 ok/stale/off 区分。
    view.date = state_date;
    view.source_state = source_state;
    view.reason_code = reason_code;
    view.reason_text = reason_text;
    view.diagnostic = reason_text;

    const auto day = aggregate_series(rows, "day", caliber, today_iso, caliber);
    const auto month = aggregate_series(rows, "month", caliber, today_iso, caliber);
    view.day_up = day.up.value_or(0);
    view.day_down = day.down.value_or(0);
    view.month_up = month.up.value_or(0);
    view.month_down = month.down.value_or(0);

    for (const auto& r : rows) {
        const auto agg = aggregate_series({r}, "day", caliber, r.date, caliber);
        contracts::TrafficHistoryRowView row;
        row.date = r.date;
        row.up = agg.up.value_or(0);
        row.down = agg.down.value_or(0);
        view.history.push_back(std::move(row));
    }

    if (source_state == "ok") {
        view.caliber = caliber_bundle(rows, today_iso, caliber);
    } else {
        view.caliber = nullptr;
    }
    return view;
}

TrafficSourceRefresh::TrafficSourceRefresh(ConfigProvider config_provider,
                                           EndpointDirProvider endpoint_dir,
                                           contracts::TrafficSnapshotPort* snapshot_port,
                                           TrafficAgentPort* agent_port, Clock clock,
                                           DateProvider date_provider)
    : config_provider_(std::move(config_provider)),
      endpoint_dir_(std::move(endpoint_dir)),
      snapshot_port_(snapshot_port),
      agent_port_(agent_port),
      clock_(std::move(clock)),
      date_provider_(date_provider ? std::move(date_provider) : default_today_iso) {}

void TrafficSourceRefresh::tick(double now, bool once) {
    if (once) return;  // --once 无事件循环, 不跑定时刷新。
    const contracts::ConfigView cfg = config_provider_();
    const std::string signature = source_signature(cfg);
    const bool signature_changed = !have_signature_ || signature != last_signature_;
    last_signature_ = signature;
    have_signature_ = true;

    const double interval = cfg.traffic_source.refresh_interval > 0.0 ? cfg.traffic_source.refresh_interval : 600.0;
    // 指纹变化(切源/改口径/改路径)越过节流立即刷新, 不等下一个 interval。
    if (have_last_run_ && !signature_changed && now - last_run_ < interval) return;
    last_run_ = now;
    have_last_run_ = true;
    refresh_now(cfg);
}

void TrafficSourceRefresh::publish_off(const contracts::ConfigView& cfg) {
    (void)cfg;
    contracts::TrafficSnapshotView off;
    off.source_state = "off";
    // Python _publish 每条都盖 date = 当日 ISO(对齐 :582), 不按 ok/stale/off 区分。
    off.date = date_provider_ ? date_provider_() : default_today_iso();
    off.reason_code = "source_off";
    off.caliber = nullptr;
    if (snapshot_port_) {
        snapshot_port_->publish_source(off);
        snapshot_port_->publish_anomaly(std::optional<contracts::WebJson>(contracts::WebJson(nullptr)));
    }
}

void TrafficSourceRefresh::refresh_anomaly(const contracts::ConfigView& cfg) {
    if (!agent_port_) return;
    // provider=cpp 工具 last_spike 恒空: 经同一端口取数, 不可达/无键都不伪造对象。
    const auto [reachable, spike] = agent_port_->fetch_last_spike_reachable();
    if (!reachable) return;  // 不可达/异常: 保留旧段, 不覆盖。
    // 可达无键 -> 显式清空段(对齐 Python publish_anomaly(None)); 有键 -> 发布对象。
    if (spike.has_value()) {
        snapshot_port_->publish_anomaly(spike);
    } else {
        snapshot_port_->publish_anomaly(std::optional<contracts::WebJson>(contracts::WebJson(nullptr)));
    }
}

void TrafficSourceRefresh::refresh_now(const contracts::ConfigView& cfg) {
    if (!cfg.traffic_source.enabled) {
        publish_off(cfg);
        return;
    }
    const std::string caliber = trim_copy(cfg.traffic_source.caliber);
    const std::string caliber_key = caliber.empty() ? "wan" : caliber;
    const std::string path = resolve_dat_path(cfg, endpoint_dir_);

    std::vector<DayRow> rows;
    std::string source_state = "ok";
    std::string reason_code;
    std::string reason_text;
    if (path.empty()) {
        source_state = "stale";
        reason_code = CODE_SOURCE_MISSING;
        reason_text = source_unavailable_reason(cfg);
    } else {
        const auto result = read_source_series(path);
        if (result.fail.has_value()) {
            source_state = "stale";
            reason_code = result.fail->code;
            reason_text = result.fail->text;
        } else {
            rows = result.rows;
        }
    }

    const std::string today = date_provider_ ? date_provider_() : default_today_iso();
    auto view = build_source_view(rows, today, caliber_key, source_state, reason_code, reason_text, today);

    // ok 分支 day 行高水位钳制(内存, 不落盘): 回退不刷回; 钳制结果回种, 且 _hw 重置为仅当前
    // 当日/口径单键(对齐 Python publish_source:513, 按日/口径清零)。
    if (source_state == "ok") {
        const std::string hw_key = today + "|" + caliber_key;
        auto it = high_water_.find(hw_key);
        if (it == high_water_.end()) {
            high_water_[hw_key] = {view.day_up, view.day_down};
        } else {
            view.day_up = std::max(view.day_up, it->second.first);
            view.day_down = std::max(view.day_down, it->second.second);
            it->second = {view.day_up, view.day_down};
        }
        high_water_ = {{hw_key, high_water_[hw_key]}};
    }

    if (snapshot_port_) {
        snapshot_port_->publish_source(view);
        refresh_anomaly(cfg);
    }
}

}  // namespace auto_qb::app
