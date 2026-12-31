#include "auto_qb/hr/module.hpp"

#include <algorithm>
#include <ctime>

#include "auto_qb/hr/resolve.hpp"
#include "auto_qb/hr/store.hpp"

namespace auto_qb::hr {

const char* HrModule::module_name() { return "hr"; }

HrModule::HrModule(ConfigProvider config, std::string data_dir, Clock clock)
    : config_(std::move(config)), data_dir_(std::move(data_dir)), clock_(std::move(clock)) {}

double HrModule::now() const { return clock_ ? clock_() : static_cast<double>(std::time(nullptr)); }

std::shared_ptr<const contracts::HrCheckConfigView> HrModule::hr_config() const {
    auto cfg = config_ ? config_() : nullptr;
    if (!cfg) return std::make_shared<contracts::HrCheckConfigView>();
    return std::make_shared<contracts::HrCheckConfigView>(cfg->hr_check);
}

std::string HrModule::base_dir() const {
    auto hr = hr_config();
    if (hr && !hr->shared_dir.empty()) return hr->shared_dir;
    if (!data_dir_.empty()) return data_dir_;
    auto cfg = config_ ? config_() : nullptr;
    if (cfg && cfg->runtime && !cfg->runtime->data_dir.empty()) return cfg->runtime->data_dir;
    return "auto-qb-data";
}

std::filesystem::path HrModule::hr_data_dir() const { return hr_dir(base_dir()); }

bool HrModule::confirm_empty(const std::string& site) {
    auto cfg = hr_config();
    if (!cfg || cfg->sites.find(site) == cfg->sites.end()) return false;
    HrSiteStore store(base_dir(), site);
    HrReadResult read = store.read();
    HrSiteData data = read.data;
    if (data.empty_confirmed_at > 0.0) {
        readonly_reason_.clear();
        return true;  // 幂等：已核实不重复写/不重复记历史
    }
    const double ts = now();
    data.empty_confirmed_at = ts;
    HrHistoryEvent ev;
    ev.ts = ts;
    ev.kind = "confirm_empty";
    ev.trigger = "confirm";
    ev.action = "confirm-empty";
    ev.reason = "人工确认站点 HR 清单为空";
    ev.by = data.writer_instance.size() > 6 ? data.writer_instance.substr(0, 6) : data.writer_instance;
    data.history.push_back(ev);
    if (!store.write(data, ts)) {
        readonly_reason_ = store.last_error().empty() ? "站点文件写入失败(只读退化)" : store.last_error();
        return false;
    }
    readonly_reason_.clear();
    return true;
}

bool HrModule::refresh(const std::vector<std::string>& sites) {
    auto cfg = hr_config();
    if (!cfg || !cfg->enabled) return false;
    std::vector<std::string> targets = sites;
    if (targets.empty()) {
        for (const auto& [site, conf] : cfg->sites) if (conf.enabled) targets.push_back(site);
    }
    if (targets.empty()) return false;
    const double ts = now();
    std::vector<std::string> accepted;
    bool all_ok = true;
    for (const auto& site : targets) {
        auto it = cfg->sites.find(site);
        if (it == cfg->sites.end() || !it->second.enabled) {
            all_ok = false;
            continue;
        }
        accepted.push_back(site);
    }
    for (const auto& site : accepted) force_requests_[site] = ts;
    return all_ok && !accepted.empty();
}

bool HrModule::force_requested(const std::string& site) const {
    return force_requests_.find(site) != force_requests_.end();
}

contracts::HrSiteStatusView HrModule::build_view(const std::string& site,
                                                 const contracts::HrSiteCheckConfigView& site_conf,
                                                 const HrSiteData& data, bool enabled, double ts) const {
    contracts::HrSiteStatusView view;
    view.site = site;
    view.enabled = enabled;
    view.listing = site_conf.listing;
    view.entries = static_cast<int>(data.index.size());
    for (const auto& [_, entry] : data.index) if (entry.active) ++view.active_count;
    view.wave_ts = data.wave.wave_ts;
    view.healthy_ts = data.wave.healthy_ts;
    view.zero_rows = data.wave.zero_rows;
    view.releases_enabled = data.wave.releases_enabled;
    view.empty_confirmed_at = data.empty_confirmed_at;
    view.retry_after_until = data.retry_after_until;
    view.expires_at = data.expires_at;
    view.fetched_at = data.fetched_at;
    const std::vector<std::string> lane_order = {"A", "B", "C", "D"};
    for (const auto& lane : lane_order) {
        auto it = data.wave.lanes.find(lane);
        if (it == data.wave.lanes.end()) continue;
        const auto& st = it->second;
        contracts::HrLaneStatusView lv;
        lv.lane = lane;
        lv.status = st.status;
        lv.pages = st.pages;
        lv.rows = st.rows;
        lv.full_depth = st.full_depth;
        lv.fail_streak = st.fail_streak;
        lv.detail = st.detail;
        view.lanes.push_back(std::move(lv));
    }
    for (const auto& [_, e] : data.index) {
        contracts::HrEntryStatusView ev;
        ev.tid = e.tid;
        ev.dl_id = e.download_id();
        ev.name = e.name;
        ev.lane = e.lane;
        ev.ratio = e.ratio.value_or(0.0);
        ev.active = e.active;
        ev.done_iso = e.done_iso.value_or("");
        ev.remain_seconds = e.remain_seconds;
        ev.infohash_v1 = e.infohash_v1;
        ev.infohash_v2 = e.infohash_v2;
        view.entry_list.push_back(std::move(ev));
    }
    if (!enabled) {
        view.blocking_reason = "disabled";
    } else if (data.retry_after_until > ts) {
        view.blocking_reason = "retry-after";
    } else if (data.wave.zero_rows && data.empty_confirmed_at <= 0.0) {
        view.blocking_reason = "empty-unconfirmed";
    } else if (data.wave.wave_ts <= 0.0) {
        view.blocking_reason = "no-wave";
    }
    return view;
}

std::optional<contracts::HrSiteStatusView> HrModule::site_status(const std::string& site) const {
    auto cfg = hr_config();
    if (!cfg) return std::nullopt;
    auto it = cfg->sites.find(site);
    if (it == cfg->sites.end()) return std::nullopt;
    HrSiteStore store(base_dir(), site);
    HrReadResult read = store.read();
    bool enabled = cfg->enabled && it->second.enabled;
    auto view = build_view(site, it->second, read.data, enabled, now());
    if (read.corrupt) {
        view.diagnostic = read.error.empty() ? "站点文件损坏" : read.error;
        // no-wave 是损坏后空数据的派生结果，不应掩盖损坏诊断；disabled/retry-after/empty-unconfirmed 更优先。
        if (view.blocking_reason.empty() || view.blocking_reason == "no-wave") view.blocking_reason = "corrupt-file";
    }
    return view;
}

std::vector<contracts::HrSiteStatusView> HrModule::site_statuses() const {
    std::vector<contracts::HrSiteStatusView> out;
    auto cfg = hr_config();
    if (!cfg) return out;
    const double ts = now();
    for (const auto& [site, site_conf] : cfg->sites) {
        HrSiteStore store(base_dir(), site);
        HrReadResult read = store.read();
        bool enabled = cfg->enabled && site_conf.enabled;
        auto view = build_view(site, site_conf, read.data, enabled, ts);
        if (read.corrupt) {
            view.diagnostic = read.error.empty() ? "站点文件损坏" : read.error;
            if (view.blocking_reason.empty() || view.blocking_reason == "no-wave") view.blocking_reason = "corrupt-file";
        }
        out.push_back(std::move(view));
    }
    return out;
}

std::vector<contracts::HrHistoryEventView> HrModule::history(const std::string& site, std::size_t limit) const {
    auto cfg = hr_config();
    if (!cfg || cfg->sites.find(site) == cfg->sites.end()) return {};
    HrSiteStore store(base_dir(), site);
    HrReadResult read = store.read();
    const auto& hist = read.data.history;
    std::size_t start = 0;
    if (limit > 0 && hist.size() > limit) start = hist.size() - limit;
    std::vector<contracts::HrHistoryEventView> out;
    for (std::size_t i = start; i < hist.size(); ++i) {
        const auto& e = hist[i];
        contracts::HrHistoryEventView v;
        v.ts = e.ts;
        v.kind = e.kind;
        v.trigger = e.trigger;
        v.action = e.action;
        v.reason = e.reason;
        v.reason_kind = e.reason_kind;
        v.pages = e.pages;
        v.rows = e.rows;
        v.by = e.by;
        out.push_back(std::move(v));
    }
    return out;
}

std::shared_ptr<const std::map<std::string, HrSiteView>> HrModule::site_views() const {
    auto out = std::make_shared<std::map<std::string, HrSiteView>>();
    auto cfg = config_ ? config_() : nullptr;
    if (!cfg) return out;
    // 全局总开关回落闸门(对齐 Python runtime.judge): hr_check.enabled=false 时全体回到
    // 本地判据, 即使上一会话残留站点文件也不装配视图, 零静默变更。
    if (!cfg->hr_check.enabled) return out;
    const double ts = now();
    for (const auto& tracker : cfg->trackers) {
        if (!tracker.hr_check.has_value() || !tracker.hr_check->enabled) continue;
        // 每个绑定站点文件在本快照只读一次; 损坏/缺失回空数据, 判定侧得 NoEvidence 走本地兜底。
        HrSiteStore store(base_dir(), tracker.name);
        HrReadResult read = store.read();
        (*out)[tracker.name] =
            build_site_view(tracker.name, tracker.hr_check->listing, read.data, "ok", ts);
    }
    return out;
}

}  // namespace auto_qb::hr