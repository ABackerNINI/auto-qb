#pragma once

#include <cstdint>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::contracts {

struct QbConfigView {
    std::string host = "127.0.0.1";
    std::string base_url = "http://127.0.0.1:8080";
    int port = 8080;
    std::string username;
    std::string password;
    std::string api_key;
};

struct RuntimeConfigView {
    double main_tick = 2.0;
    double sync_interval = 1.5;
    double state_save_interval = 120.0;
    int max_tasks_per_tick = 20;
    double interval = 60.0;
    std::string data_dir = "auto-qb-data";
    std::string state_file = "auto-qb-data/state.json";
};

struct QbTrafficConfigView {
    bool enabled = false;
    int sample_interval_multiplier = 1;
    double flush_interval = 600.0;
    double raw_window = 86400.0;
    double rollup_window = 2592000.0;
};

struct TrafficMonitorSourceConfigView {
    std::string dat_path;
};

struct GlobalTrafficMonitorSourceConfigView {
    std::string tool_dir;
    std::string tool_exe;
    double notify_cooldown_s = 600.0;
};

// gtm-c++ 来源参数(对齐 Python GlobalTrafficMonitorCppSourceConfig): 无 data_dir,
// 数据目录由工具发现指针 endpoint.json 报出, 配置里不存副本。
struct GlobalTrafficMonitorCppSourceConfigView {
    std::string tool_dir;
    std::string tool_exe;
};

struct TrafficSourceConfigView {
    bool enabled = true;
    std::string provider = "traffic_monitor";
    // 自动化口径: wan(默认) / total(对齐 Python TrafficSourceConfig.caliber)。
    std::string caliber = "wan";
    double refresh_interval = 600.0;
    TrafficMonitorSourceConfigView traffic_monitor;
    GlobalTrafficMonitorSourceConfigView global_traffic_monitor;
    GlobalTrafficMonitorCppSourceConfigView global_traffic_monitor_cpp;
};

struct SpeedCurvePointView {
    std::int64_t threshold_bytes = 0;
    std::int64_t speed_bytes_per_second = 0;
};

struct SpeedPeriodCurveView {
    std::string period;
    std::optional<std::vector<SpeedCurvePointView>> upload_points;
    std::optional<std::vector<SpeedCurvePointView>> download_points;
};

struct SpeedPolicyConfigView {
    std::vector<SpeedPeriodCurveView> curves;
    // 0 means "use runtime.interval" (Python Optional[float] semantic).
    double interval_seconds = 0.0;
    bool enabled = true;
};

struct DownloadFuseConfigView {
    bool enabled = false;
    std::int64_t download_limit_bytes_per_second = 13LL * 1024;
    int confirm_ticks = 3;
    std::string fuse_tag = "zFusePaused";
};

// 本地 HR 规则(对齐 Python HRRule / record.py 本地判定口径)。
struct HrSiteCheckConfigView;  // 前向声明保留(下方 TrackerConfigView.hr_check 使用)

struct HrRuleView {
    bool present = false;
    std::int64_t required_seeding_time = 0;    // 要求做种时长(秒)
    std::int64_t extra_seeding_time = 0;       // 额外做种时间(秒)
    double required_share_ratio = 0.0;         // 分享率要求, 0 = 不要求
    // 触发条件: "dlratio" + 下载比例阈值(0,1]; "dlsize" + 下载量阈值(字节)。
    std::string condition_type = "dlratio";
    double condition_value = 0.8;
    std::vector<std::string> exclude_tags;
    std::vector<std::string> exclude_categories;

    // 原始时间字符串(如 "3D"/"12H"), 用于 ${required_seeding_time} 变量替换(Python HRRule.required_seeding_time_raw)。
    std::string required_seeding_time_raw;
    // 输出设置(站点覆盖全局后的最终值; 对齐 Python HRRule 输出字段)。空串 = 不打标/不设置。
    std::string add_tag;
    std::string add_category;
    bool overwrite_category = false;
    std::string add_tag_for_satisfied;
    std::string add_category_for_satisfied;
    bool overwrite_category_for_satisfied = false;

    // 要求做种基准(秒) = required + extra(Python HRRule.required_total_seeding_time)。
    [[nodiscard]] std::int64_t required_total_seeding_time() const {
        return required_seeding_time + extra_seeding_time;
    }
};

// HR 在线核实绑定结果视图(Python SiteHrCheckConfig): 由 hr_check.sites.<档案 id> 派生填充。
struct HrSiteCheckConfigView {
    bool enabled = false;
    std::string tracker;
    double refresh_interval = 43200.0;
    double idle_refresh_interval = 86400.0;
    std::string adapter;
    std::string hr_page_url;
    std::string download_path;
    std::string page_param = "page";
    std::string listing;
    double required_seeding_time = 0.0;
    bool fetchable() const { return enabled && listing == "list"; }
};

struct TrackerConfigView {
    std::string name;
    std::vector<std::string> domains;
    std::vector<std::string> tags;
    std::vector<std::string> remove_tags;
    bool remove_similar_tags = false;
    std::vector<std::string> groups;
    std::vector<std::string> rules;
    int upload_speed_limit = 0;
    int download_speed_limit = 0;
    HrRuleView hr;
    // HR 在线核实绑定结果视图(Python TrackerConfig.hr_check): 由 hr_check.sites.<档案 id>
    // 经显式 tracker 直取 / 档案 announce 域交集派生填充; nullopt = 未绑定。
    std::optional<HrSiteCheckConfigView> hr_check;
};

struct RuleConditionView {
    // 组合节点: "all" / "any" / "not"；叶子节点: 条件名（size/tags/path/...）。
    std::string kind;
    std::string scalar;                     // 单值条件（size/seedtime/upload_ratio/hr/expr）
    std::vector<std::string> list;          // 列表条件（path/category/tags/state/...）
    std::map<std::string, std::string> fields;  // 对象条件（date_time/freespace）
    std::vector<RuleConditionView> children;
};

struct RuleActionView {
    std::string type;
    std::vector<std::string> tags;          // add_tags（兼容旧构造形态）
    std::vector<std::string> patterns;      // remove_tags
    std::string scalar;                     // add_category.format / move_to.path / 限速值
    std::map<std::string, std::string> params;  // overwrite 等扁平参数
    std::string policy = "stop";            // stop / continue / retry
    int retries = 3;
    double backoff = 60.0;
    // 旧扁平构造 `{ "add_tags", tags }` 只填 type/tags；其余字段保持默认。
    RuleActionView() = default;
    RuleActionView(std::string action_type, std::vector<std::string> action_tags)
        : type(std::move(action_type)), tags(std::move(action_tags)) {}
};

struct EpisodeTagsConfigView {
    bool enabled = false;
    std::string add_tag_single = "zE${episode_first}";
    std::string add_tag_multi = "zE${episode_first}-${episode_last}";
};

struct GroupingConfigView {
    bool enabled = true;
    bool check_missing_files = true;
    std::string missing_tag = "MISSING";
    bool cross_group_conflict_check = false;
};

struct RelocateConfigView {
    bool enabled = false;
    int alias_file_threshold = 8;
    int hard_max_links = 2000;
    std::string verify = "size";
    bool allow_uac = true;
    double move_stall_timeout = 600.0;
    double move_warn_after = 7200.0;
    std::int64_t low_space_warn = 10LL * 1024 * 1024 * 1024;
    bool assume_shared = false;
    std::string pending_tag;
    std::string bt_backup;
    bool foreign_torrent = true;
};

struct RuleView {
    std::string group;
    std::string name;
    std::string trigger = "interval";  // interval/on_torrent_added/on_torrent_deleted/on_torrent_state_enum_changed/on_torrent_field_changed
    bool enabled = true;
    std::string size_condition;  // 兼容旧构造：等价于 conditions 中单个 size 叶子
    double cooldown = 0.0;
    std::string execute_once;    // "never"/"once"/"daily"/"hourly"（兼容旧 "per_state"）
    double interval = 0.0;       // interval 触发器的周期间隔（秒）；0 表示每个 tick
    std::string evaluation = "all";
    std::vector<std::string> watch_fields;
    bool has_conditions = false;
    RuleConditionView conditions;  // 条件树（组合/叶子）
    std::vector<RuleActionView> actions;
};

struct HrChannelConfigView {
    bool enabled = false;
    std::string name;
    std::string host = "127.0.0.1";
    int port = 0;
    int discovery_port = 18788;
    std::string pairing = "auto";
    std::string token;
    std::string extension_id;
    double request_timeout = 180.0;
};

struct HrCheckConfigView {
    bool enabled = false;
    double min_interval = 90.0;
    int max_requests_per_day = 240;
    int max_pages_per_wave = 30;
    std::string allow_window;
    std::string shared_dir;
    double reuse_window = 7200.0;
    HrChannelConfigView channel;
    std::map<std::string, HrSiteCheckConfigView> sites;
};

struct TransferPathMapView {
    std::string from;
    std::string to;
};

struct TransferTargetView {
    std::string name;
    std::string type = "qb";
    std::string base_url;
    std::string username;
    std::string password;
    std::string api_key;
    bool enabled = false;
    bool skip_check = true;
    std::string after_state = "keep";
    // Missing keys are materialized with the Python defaults: all fields on
    // except super_seeding. save_path is always forced true by validation.
    std::map<std::string, bool> fields;
    std::vector<TransferPathMapView> path_map;
};

struct TransferConfigView {
    std::vector<TransferTargetView> targets;
};

inline const std::vector<std::string>& transfer_field_keys() {
    static const std::vector<std::string> keys = {
        "save_path", "category", "tags", "share_ratio_limit", "seeding_time_limit",
        "up_limit", "down_limit", "super_seeding"};
    return keys;
}

inline std::map<std::string, bool> default_transfer_fields() {
    std::map<std::string, bool> fields;
    for (const auto& key : transfer_field_keys()) fields[key] = (key != "super_seeding");
    return fields;
}

struct NotifyChannelView {
    std::string type = "platform";
    std::map<std::string, std::string> options;
};

struct NotifyConfigView {
    bool enabled = false;
    std::string min_level = "ERROR";
    std::string quiet_hours;
    int max_per_hour = 20;
    double dedup_window_seconds = 600.0;
    std::vector<NotifyChannelView> channels{{"platform", {}}};
};

struct WebConfigView {
    bool enabled = false;
    std::string host = "127.0.0.1";
    int port = 8080;
    std::string token;
    bool skip_local_verify = false;
    bool skip_check_menu = false;
    std::string ctx_menu_json;
    TransferConfigView transfer;
};

struct FsView {
    // config.fs.path_map: 逻辑空间前缀 -> 容器挂载点(from/to, 对齐 Python FsConfig)。
    // 空表 = 宿主直跑现状(Local 语义, 恒可探测); 非空 = Mapped 语义, 映射 miss 即「不可判定」。
    std::vector<TransferPathMapView> path_map;
};

struct ConfigView {
    std::shared_ptr<const QbConfigView> qb;
    std::shared_ptr<const RuntimeConfigView> runtime;
    FsView fs;
    std::vector<TrackerConfigView> trackers;
    std::vector<RuleView> rules;
    EpisodeTagsConfigView add_episode_tags;
    GroupingConfigView grouping;
    RelocateConfigView relocate;
    bool remove_similar_tags = false;
    std::string maintenance_tag_mode = "interval";
    std::vector<std::string> delete_tags;
    std::vector<std::string> delete_tags_if_has_no_torrents;
    std::string skip_checking_tag = "zSkipChecked";
    bool dry_run_configured = false;
    // Absent qb_traffic section means disabled (Python Config.qb_traffic is Optional).
    std::optional<QbTrafficConfigView> qb_traffic;
    // Absent traffic_source section keeps the Python defaults.
    TrafficSourceConfigView traffic_source;
    // Absent global_speed_limit_curve means the speed policy is not configured.
    std::optional<SpeedPolicyConfigView> speed_policy;
    // download_fuse is always materialized; its Python default is disabled.
    DownloadFuseConfigView download_fuse;
    HrCheckConfigView hr_check;
    // web is materialized with conservative defaults even when the YAML section
    // is absent; transfer targets are an empty vector by default.
    WebConfigView web;
    NotifyConfigView notify;
};

}  // namespace auto_qb::contracts