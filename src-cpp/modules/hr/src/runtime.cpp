#include "auto_qb/hr/runtime.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <ctime>
#include <iomanip>
#include <random>
#include <sstream>

#include "auto_qb/hr/adapters.hpp"
#include "auto_qb/hr/store.hpp"
#include "auto_qb/hr/wave.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/logging.hpp"

namespace auto_qb::hr {
namespace {

constexpr double kWorkerPollInterval = 60.0;
constexpr double kJitterRatio = 0.25;

double wall_epoch() {
    return static_cast<double>(std::chrono::duration_cast<std::chrono::seconds>(
        std::chrono::system_clock::now().time_since_epoch()).count());
}

std::string local_day_key(double epoch) {
    const std::time_t t = static_cast<std::time_t>(epoch);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &t);
#else
    localtime_r(&t, &local);
#endif
    std::ostringstream oss;
    oss << std::put_time(&local, "%Y-%m-%d");
    return oss.str();
}

std::string trim_copy(const std::string& s) {
    std::size_t begin = 0;
    while (begin < s.size() && std::isspace(static_cast<unsigned char>(s[begin]))) ++begin;
    std::size_t end = s.size();
    while (end > begin && std::isspace(static_cast<unsigned char>(s[end - 1]))) --end;
    return s.substr(begin, end - begin);
}

bool in_allow_window(double epoch, const std::string& spec) {
    if (spec.empty()) return true;
    const auto dash = spec.find('-');
    if (dash == std::string::npos) return true;
    auto parse_hhmm = [](const std::string& s) -> int {
        const auto colon = s.find(':');
        if (colon == std::string::npos) return -1;
        try {
            const int h = std::stoi(trim_copy(s.substr(0, colon)));
            const int m = std::stoi(trim_copy(s.substr(colon + 1)));
            if (h < 0 || h > 23 || m < 0 || m > 59) return -1;
            return h * 60 + m;
        } catch (...) {
            return -1;
        }
    };
    const int start = parse_hhmm(spec.substr(0, dash));
    const int end = parse_hhmm(spec.substr(dash + 1));
    if (start < 0 || end < 0) return true;  // 配置期已校验，运行期畸形不误拦
    const std::time_t t = static_cast<std::time_t>(epoch);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &t);
#else
    localtime_r(&t, &local);
#endif
    const int cur = local.tm_hour * 60 + local.tm_min;
    if (start <= end) return cur >= start && cur < end;
    return cur >= start || cur < end;  // 跨午夜
}

double jittered_interval(double min_interval) {
    static thread_local std::mt19937 gen(static_cast<unsigned>(std::chrono::steady_clock::now()
        .time_since_epoch().count() ^ reinterpret_cast<std::uintptr_t>(&gen)));
    std::uniform_real_distribution<double> dist(0.0, kJitterRatio);
    return min_interval * (1.0 + dist(gen));
}

bool is_loopback_host(const std::string& host) {
    return host == "127.0.0.1" || host == "localhost" || host == "::1" || host.empty();
}

bool valid_token_chars(const std::string& token) {
    if (token.empty()) return false;
    for (unsigned char c : token) {
        if (c < 0x21 || c > 0x7e) return false;
    }
    return true;
}

bool valid_extension_id(const std::string& id) {
    if (id.empty()) return true;
    if (id.size() != 32) return false;
    for (char c : id) {
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) return false;
    }
    return true;
}

std::string url_scheme(const std::string& url) {
    const auto pos = url.find("://");
    if (pos == std::string::npos) return "https";
    std::string scheme = url.substr(0, pos);
    std::transform(scheme.begin(), scheme.end(), scheme.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return scheme == "http" ? "http" : "https";
}

std::string config_signature(const contracts::HrCheckConfigView& hr) {
    Json sig = {{"enabled", hr.enabled}, {"min_interval", hr.min_interval},
                {"max_requests_per_day", hr.max_requests_per_day},
                {"allow_window", hr.allow_window}, {"shared_dir", hr.shared_dir},
                {"channel", {{"enabled", hr.channel.enabled}, {"name", hr.channel.name},
                             {"host", hr.channel.host}, {"port", hr.channel.port},
                             {"discovery_port", hr.channel.discovery_port},
                             {"pairing", hr.channel.pairing}, {"token", hr.channel.token},
                             {"extension_id", hr.channel.extension_id},
                             {"request_timeout", hr.channel.request_timeout}}}};
    Json sites = Json::array();
    for (const auto& [name, conf] : hr.sites) {
        sites.push_back({{"site", name}, {"enabled", conf.enabled}, {"tracker", conf.tracker},
                         {"adapter", conf.adapter}, {"hr_page_url", conf.hr_page_url},
                         {"download_path", conf.download_path}, {"page_param", conf.page_param},
                         {"listing", conf.listing}, {"refresh_interval", conf.refresh_interval},
                         {"idle_refresh_interval", conf.idle_refresh_interval}});
    }
    sig["sites"] = std::move(sites);
    return sig.dump();
}

}  // namespace

Json HrSiteRunReport::to_json() const {
    return {{"site", site}, {"action", action}, {"reason", reason}, {"pages", pages},
            {"entries", entries}, {"releases_signed", releases_signed},
            {"elapsed_s", elapsed_s}, {"ts", ts}, {"force", force}};
}

Json HrRuntimeStatus::to_json() const {
    Json results = Json::array();
    for (const auto& r : last_results) results.push_back(r.to_json());
    return {{"enabled", enabled}, {"worker_running", worker_running}, {"fetch_enabled", fetch_enabled},
            {"poll_interval", poll_interval}, {"channel", channel.to_json()},
            {"last_run_ts", last_run_ts}, {"rounds", rounds},
            {"last_results", std::move(results)}, {"note", note}};
}

HrRuntime::HrRuntime(ConfigProvider config, std::string data_dir, Clock clock)
    : config_(std::move(config)), data_dir_(std::move(data_dir)), clock_(std::move(clock)) {
    if (!clock_) clock_ = wall_epoch;
}

HrRuntime::~HrRuntime() { stop(); }

std::string HrRuntime::base_dir(const contracts::HrCheckConfigView& cfg) const {
    if (!cfg.shared_dir.empty()) return cfg.shared_dir;
    if (!data_dir_.empty()) return data_dir_;
    auto cfg_view = config_ ? config_() : nullptr;
    if (cfg_view && cfg_view->runtime && !cfg_view->runtime->data_dir.empty()) {
        return cfg_view->runtime->data_dir;
    }
    return "auto-qb-data";
}

std::vector<std::string> HrRuntime::fetchable_sites(const contracts::HrCheckConfigView& cfg) const {
    std::vector<std::string> out;
    for (const auto& [site, conf] : cfg.sites) {
        if (conf.fetchable()) out.push_back(site);
    }
    std::sort(out.begin(), out.end());
    return out;
}

bool HrRuntime::start(std::string& error) {
    auto cfg_view = config_ ? config_() : nullptr;
    if (!cfg_view) {
        error = "HR 运行时配置不可用";
        return false;
    }
    const auto& hr = cfg_view->hr_check;
    if (!hr.enabled) {
        enabled_.store(false);
        error.clear();
        return true;
    }
    if (worker_running_.load()) {
        error.clear();
        return true;
    }
    const std::string base = base_dir(hr);
    std::string identity_dir = data_dir_;
    if (identity_dir.empty() && cfg_view->runtime && !cfg_view->runtime->data_dir.empty()) {
        identity_dir = cfg_view->runtime->data_dir;
    }
    if (identity_dir.empty()) identity_dir = base;
    std::error_code ec;
    platform::ensure_directory(base);
    if (identity_dir != base) platform::ensure_directory(identity_dir);
    // 发现条目 / token / pairing 与 Python 同以 data_dir 为身份；共享站点文件只影响站点目录。
    instance_id_ = hr_registry_entry_id(identity_dir);
    writer_instance_ = hr_writer_id();
    instance_name_ = trim_copy(hr.channel.name);
    if (instance_name_.empty()) {
        identity_dir = trim_copy(identity_dir);
        instance_name_ = std::filesystem::path(identity_dir).filename().string();
        if (instance_name_.empty()) instance_name_ = identity_dir;
    }

    if (hr.channel.enabled) {
        const std::string host = trim_copy(hr.channel.host);
        if (!is_loopback_host(host) && (hr.channel.pairing == "off" || hr.channel.token.empty())) {
            error = "非本机 HR 取数通道必须启用 pairing 且显式配置 token, 拒绝裸暴露";
            return false;
        }
        if (!hr.channel.token.empty() && !valid_token_chars(hr.channel.token)) {
            error = "HR 通道 token 含非法字符(只允许可见 ASCII), 拒绝启动";
            return false;
        }
        if (!valid_extension_id(hr.channel.extension_id)) {
            error = "HR 通道 extension_id 非法(须为 32 位小写字母数字或留空), 拒绝启动";
            return false;
        }
    }

    queue_ = std::make_unique<HrTaskQueue>(clock_);
    url_policy_ = std::make_unique<HrUrlPolicy>(hr.sites);
    if (hr.channel.enabled) {
        token_ = resolve_hr_token(hr.channel.token, identity_dir);
        HrChannelServer::Options ch_opt;
        ch_opt.host = hr.channel.host;
        ch_opt.port = hr.channel.port;
        ch_opt.token = token_;
        ch_opt.extension_id = hr.channel.extension_id;
        ch_opt.data_dir = identity_dir;
        ch_opt.config_token = !hr.channel.token.empty();
        ch_opt.poll_hint_s = kDefaultPollHint;
        ch_opt.sites_fn = [this]() {
            std::vector<std::pair<std::string, std::string>> out;
            auto cfg = config_ ? config_() : nullptr;
            if (!cfg) return out;
            for (const auto& site : fetchable_sites(cfg->hr_check)) {
                const auto& conf = cfg->hr_check.sites.at(site);
                const std::string host = HrUrlPolicy::host_of(conf.hr_page_url);
                if (!host.empty()) out.emplace_back(site, url_scheme(conf.hr_page_url) + "://" + host);
            }
            return out;
        };
        ch_opt.force_fn = [this](const std::vector<std::string>& sites) {
            return request_refresh(sites);
        };
        channel_ = std::make_unique<HrChannelServer>(*queue_, std::move(ch_opt));
        if (!channel_->start(error)) {
            channel_.reset();
            queue_.reset();
            return false;
        }
        fetcher_ = std::make_unique<HrChannelFetcher>(
            *queue_, *url_policy_, hr.channel.request_timeout > 0 ? hr.channel.request_timeout : 180.0,
            [this] { return channel_ && channel_->running(); });
        fetch_enabled_.store(true);
        platform::log_info("HR 取数通道 token 来源: " +
                           std::string(hr.channel.token.empty() ? "file" : "config") + " (" +
                           hr_token_path(identity_dir) + ")");

        if (hr.channel.discovery_port > 0) {
            HrDiscoveryServer::Options disc_opt;
            disc_opt.host = hr.channel.host;
            disc_opt.port = hr.channel.discovery_port;
            disc_opt.pairing = hr.channel.pairing;
            disc_opt.pairing_secret = pairing_needed(hr.channel.pairing, hr.channel.host)
                                          ? resolve_hr_pairing_secret(identity_dir) : "";
            disc_opt.extension_id = hr.channel.extension_id;
            disc_opt.data_dir = identity_dir;
            disc_opt.instance_id = instance_id_;
            disc_opt.instance_name = instance_name_;
            disc_opt.endpoint = "http://" + hr.channel.host + ":" +
                                std::to_string(channel_->port());
            disc_opt.token = token_;
            discovery_ = std::make_unique<HrDiscoveryServer>(std::move(disc_opt));
            // 发现端口被占时顺延 7 个候选；全占则数据端点照常，发现退手动。
            std::string disc_error;
            bool bound = false;
            for (int offset = 0; offset <= 7; ++offset) {
                discovery_->set_candidate_port(hr.channel.discovery_port + offset);
                if (discovery_->start(disc_error)) {
                    bound = true;
                    break;
                }
            }
            if (!bound) {
                platform::log_warn("HR 发现端点所有候选端口均不可用, 已降级为手动配置: " + disc_error);
                discovery_.reset();
            } else if (!discovery_->pairing_secret().empty()) {
                platform::log_info("HR 发现端点配对展示码: " + pairing_display_code(discovery_->pairing_secret()));
            }
        }
    } else {
        fetch_enabled_.store(false);
        platform::log_info("HR 取数通道未启用: 本实例只读共享站点文件, 不发起站点取数");
    }

    enabled_.store(true);
    applied_signature_ = config_signature(hr);
    stop_requested_.store(false);
    poll_interval_.store(kWorkerPollInterval);
    worker_running_.store(true);
    thread_ = std::thread([this] { loop(); });
    error.clear();
    platform::log_info("HR 取数线程已启动: 每 " + std::to_string(kWorkerPollInterval) +
                       "s 自唤醒检查站点; 可取数站点数=" +
                       std::to_string(fetchable_sites(hr).size()));
    return true;
}

bool HrRuntime::apply(std::string& error) {
    auto cfg_view = config_ ? config_() : nullptr;
    if (!cfg_view) {
        error = "HR 运行时配置不可用";
        return false;
    }
    const std::string signature = config_signature(cfg_view->hr_check);
    const bool was_running = worker_running_.load();
    const bool was_enabled = enabled_.load();
    if (was_running && signature == applied_signature_) {
        error.clear();
        return true;
    }
    if (was_running || was_enabled) stop();
    return start(error);
}

void HrRuntime::stop() {
    stop_requested_.store(true);
    cv_.notify_all();
    if (queue_) queue_->cancel_all("HR 取数线程正在停止");
    if (thread_.joinable()) thread_.join();
    worker_running_.store(false);
    if (channel_) channel_->stop();
    if (discovery_) discovery_->stop();
    fetcher_.reset();
    channel_.reset();
    discovery_.reset();
    url_policy_.reset();
    queue_.reset();
    applied_signature_.clear();
    enabled_.store(false);
    fetch_enabled_.store(false);
}

void HrRuntime::wake() {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        force_all_ = false;
        force_sites_.clear();
    }
    cv_.notify_all();
}

std::vector<std::string> HrRuntime::request_refresh(const std::vector<std::string>& sites) {
    auto cfg_view = config_ ? config_() : nullptr;
    if (!cfg_view || !cfg_view->hr_check.enabled || !worker_running_.load()) return {};
    const auto allowed = fetchable_sites(cfg_view->hr_check);
    std::set<std::string> allowed_set(allowed.begin(), allowed.end());
    std::vector<std::string> want;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (sites.empty()) {
            force_all_ = true;
            force_sites_.clear();
            want = allowed;
        } else {
            for (const auto& s : sites) {
                if (allowed_set.count(s) && force_sites_.insert(s).second) want.push_back(s);
            }
        }
    }
    cv_.notify_all();
    std::sort(want.begin(), want.end());
    return want;
}

void HrRuntime::loop() {
    std::unique_lock<std::mutex> lock(mutex_);
    while (!stop_requested_.load()) {
        const double interval = poll_interval_.load() > 0 ? poll_interval_.load() : kWorkerPollInterval;
        const bool has_force = force_all_ || !force_sites_.empty();
        cv_.wait_for(lock, std::chrono::duration<double>(has_force ? 0.0 : interval),
                     [this] { return stop_requested_.load() || force_all_ || !force_sites_.empty(); });
        if (stop_requested_.load()) break;
        const bool force_now = force_all_ || !force_sites_.empty();
        lock.unlock();
        try {
            run_once(force_now);
        } catch (const std::exception& e) {
            platform::log_error(std::string("HR 取数线程波次异常: ") + e.what());
        } catch (...) {
            platform::log_error("HR 取数线程波次未知异常");
        }
        lock.lock();
    }
}

std::vector<HrSiteRunReport> HrRuntime::run_once(bool force) {
    std::lock_guard<std::mutex> run_lock(run_mutex_);
    std::set<std::string> forced_sites;
    bool force_all = false;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        force_all = force_all_;
        forced_sites = force_sites_;
        force_all_ = false;
        force_sites_.clear();
    }
    auto cfg_view = config_ ? config_() : nullptr;
    if (!cfg_view || !cfg_view->hr_check.enabled) return {};
    const auto& cfg = cfg_view->hr_check;
    const bool should_force = force || force_all || !forced_sites.empty();
    std::vector<HrSiteRunReport> reports;
    for (const auto& site : fetchable_sites(cfg)) {
        if (stop_requested_.load()) break;
        const bool site_force = should_force &&
                                (force || force_all || forced_sites.count(site) > 0);
        try {
            reports.push_back(run_site(site, cfg, cfg.sites.at(site), site_force));
        } catch (const std::exception& e) {
            HrSiteRunReport r;
            r.site = site;
            r.action = "error";
            r.reason = std::string("波次异常: ") + e.what();
            r.ts = clock_();
            platform::log_error("HR 站点 " + site + " | " + r.reason);
            reports.push_back(std::move(r));
        }
    }
    {
        std::lock_guard<std::mutex> lock(mutex_);
        last_results_ = reports;
    }
    ++rounds_;
    last_run_ts_.store(clock_());
    return reports;
}

HrSiteRunReport HrRuntime::run_site(const std::string& site, const contracts::HrCheckConfigView& cfg,
                                    const contracts::HrSiteCheckConfigView& site_conf, bool force) {
    HrSiteRunReport report;
    report.site = site;
    report.force = force;
    report.ts = clock_();
    if (!cfg.enabled || !site_conf.fetchable()) {
        report.action = "skipped";
        report.reason = "站点未启用或非清单型";
        return report;
    }
    if (!fetcher_ || !channel_ || !channel_->running()) {
        report.action = "no-channel";
        report.reason = "本实例未启用取数通道或端点未在监听";
        return report;
    }
    HrSiteStore store(base_dir(cfg), site);
    HrReadResult read = store.read();
    HrSiteData data = read.data;
    const double now = clock_();
    if (read.corrupt) {
        report.action = "error";
        report.reason = "站点文件损坏, 拒绝覆盖: " + read.error;
        platform::log_error("HR 站点 " + site + " | " + report.reason);
        return report;
    }
    const double interval = data.wave.idle_mode ? site_conf.idle_refresh_interval : site_conf.refresh_interval;
    if (!force && data.fetched_at > 0.0 && data.expires_at > now) {
        report.action = "reused";
        report.reason = "数据仍在复用窗, 直接复用";
        report.entries = static_cast<int>(data.index.size());
        return report;
    }
    if (!force && data.wave.healthy_ts > 0.0 && now < data.wave.healthy_ts + interval) {
        report.action = "waiting";
        report.reason = "未到拉取时刻(拉取间隔, 还差 " +
                        std::to_string(static_cast<int>(data.wave.healthy_ts + interval - now)) + "s)";
        return report;
    }
    if (data.retry_after_until > now) {
        report.action = "waiting";
        report.reason = "站点要求等待(Retry-After, 还差 " +
                        std::to_string(static_cast<int>(data.retry_after_until - now)) + "s)";
        return report;
    }
    const std::string day = local_day_key(now);
    const int day_count = data.rate.day_window == day ? data.rate.day_count : 0;
    if (cfg.max_requests_per_day > 0 && day_count >= cfg.max_requests_per_day) {
        report.action = "waiting";
        report.reason = "日配额已用尽(" + std::to_string(day_count) + "/" +
                        std::to_string(cfg.max_requests_per_day) + ")";
        return report;
    }
    if (cfg.min_interval > 0.0 && data.rate.last_fetch_ts > 0.0) {
        const double due = data.rate.last_fetch_ts + jittered_interval(cfg.min_interval);
        if (now < due) {
            report.action = "waiting";
            report.reason = "未到可取时刻(间隔, 还差 " + std::to_string(static_cast<int>(due - now)) + "s)";
            return report;
        }
    }
    if (!in_allow_window(now, cfg.allow_window)) {
        report.action = "waiting";
        report.reason = "不在允许取数时段(" + cfg.allow_window + ")";
        return report;
    }

    if (store.locked_by_other(now)) {
        report.action = "waiting";
        report.reason = "站点被其它实例持锁, 本轮让位(避免空烧请求与配额)";
        return report;
    }

    HrAdapterConfig adapter_conf;
    adapter_conf.site = site;
    adapter_conf.hr_page_url = site_conf.hr_page_url;
    adapter_conf.download_path = site_conf.download_path;
    adapter_conf.page_param = site_conf.page_param;
    const auto adapter = build_adapter(site_conf.adapter, adapter_conf);
    if (!adapter) {
        report.action = "error";
        report.reason = "未登记的 adapter: " + site_conf.adapter;
        return report;
    }

    // 频控账本随 site 文件落盘：每次实际下发(页 / .torrent)都过一次预算闸并推进 last_fetch_ts 与日额。
    fetcher_->set_on_request([&]() -> bool {
        const double t = clock_();
        const std::string d = local_day_key(t);
        const int used = data.rate.day_window == d ? data.rate.day_count : 0;
        if (cfg.max_requests_per_day > 0 && used >= cfg.max_requests_per_day) return false;
        if (data.retry_after_until > t) return false;
        if (!in_allow_window(t, cfg.allow_window)) return false;
        if (cfg.min_interval > 0.0 && data.rate.last_fetch_ts > 0.0 &&
            t < data.rate.last_fetch_ts + jittered_interval(cfg.min_interval)) return false;
        if (data.rate.day_window != d) {
            data.rate.day_window = d;
            data.rate.day_count = 0;
        }
        ++data.rate.day_count;
        data.rate.last_fetch_ts = t;
        return true;
    });
    struct ResetFn {
        HrChannelFetcher* f;
        ~ResetFn() { if (f) f->set_on_request({}); }
    } reset_fn{fetcher_.get()};

    HrWaveConfig wave_conf;
    wave_conf.max_pages_per_wave = cfg.max_pages_per_wave;
    wave_conf.max_requests_per_day = cfg.max_requests_per_day;
    wave_conf.reuse_window = cfg.reuse_window;
    wave_conf.refresh_interval = site_conf.refresh_interval;
    HrWaveRunner runner(*adapter, *fetcher_, wave_conf, clock_);
    const HrWaveResult result = runner.run_wave(data, kFetchLanes, force);

    const bool written = store.write(data, clock_(), writer_instance_);
    report.action = result.action;
    report.reason = result.reason;
    report.pages = result.pages_fetched;
    report.entries = result.entries;
    report.releases_signed = result.releases_signed;
    report.elapsed_s = result.elapsed_s;
    if (!written) {
        report.reason = (report.reason.empty() ? "" : report.reason + " ; ") +
                        "锁自检失败, 未写盘(只读退化): " + store.last_error();
        platform::log_warn("HR 站点 " + site + " | " + report.reason);
    }
    if (result.had_error || result.parse_problem || result.alerted) {
        platform::log_warn("HR 站点 " + site + " | action=" + report.action + " reason=" + report.reason);
    } else {
        platform::log_info("HR 站点 " + site + " | action=" + report.action +
                           " pages=" + std::to_string(report.pages) +
                           " entries=" + std::to_string(report.entries));
    }
    return report;
}

HrRuntimeStatus HrRuntime::build_status(const contracts::HrCheckConfigView& cfg) const {
    HrRuntimeStatus out;
    out.enabled = cfg.enabled;
    out.worker_running = worker_running_.load();
    out.fetch_enabled = fetch_enabled_.load();
    out.poll_interval = poll_interval_.load();
    out.last_run_ts = last_run_ts_.load();
    out.rounds = rounds_.load();
    if (channel_) {
        out.channel = channel_->status();
    } else {
        out.channel.enabled = false;
        out.channel.note = "本实例未启用取数通道(只读共享数据)";
    }
    out.channel.enabled = cfg.channel.enabled;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        out.last_results = last_results_;
    }
    if (!cfg.enabled) out.note = "HR 在线核实未启用(config.hr_check.enabled=false)";
    else if (!out.fetch_enabled) out.note = "本实例未启用取数通道(只读共享数据)";
    else if (!out.worker_running) out.note = "取数线程未启动";
    else out.note = "";
    return out;
}

HrRuntimeStatus HrRuntime::status() const {
    auto cfg_view = config_ ? config_() : nullptr;
    if (!cfg_view) return {};
    return build_status(cfg_view->hr_check);
}

}  // namespace auto_qb::hr
