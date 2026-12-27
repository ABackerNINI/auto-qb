#include "gtm/orchestrator.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <thread>
#include <utility>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include "gtm/build_info.hpp"
#include "gtm/platform.hpp"
#include "gtm/file_io.hpp"
#include "gtm/import_merge.hpp"

namespace gtm::orch {
namespace {

namespace fs = std::filesystem;

std::string json_str(const nlohmann::json& value, const char* key) {
    const auto it = value.find(key);
    if (it == value.end() || !it->is_string()) {
        return {};
    }
    return it->get<std::string>();
}

std::string random_token(const std::function<std::string()>& generator) {
    return generator ? generator() : generate_control_token();
}

bool valid_subscribe_endpoint(const std::string& endpoint) {
    bool https = false;
    std::string host;
    int port = 0;
    std::string path;
    std::string error;
    return parse_http_endpoint(endpoint, https, host, port, path, error);
}

bool is_valid_control_token(std::string_view token) {
    // 32 字节加密随机 -> 43 字符 URL-safe base64, 无填充。
    if (token.size() != 43) {
        return false;
    }
    for (const char ch : token) {
        const bool ok = (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
                        (ch >= '0' && ch <= '9') || ch == '-' || ch == '_';
        if (!ok) {
            return false;
        }
    }
    return true;
}

// CommandLineToArgvW 兼容的引号与内部转义, 避免路径含空格/引号时被拆参或劫持。
std::wstring quote_command_arg(const std::wstring& arg) {
    std::wstring out = L"\"";
    std::size_t backslashes = 0;
    for (const wchar_t ch : arg) {
        if (ch == L'\\') {
            ++backslashes;
            continue;
        }
        if (ch == L'"') {
            out.append(backslashes * 2 + 1, L'\\');
            out.push_back(L'"');
            backslashes = 0;
            continue;
        }
        out.append(backslashes, L'\\');
        backslashes = 0;
        out.push_back(ch);
    }
    out.append(backslashes * 2, L'\\');
    out.push_back(L'"');
    return out;
}

bool build_autostart_command(const OrchestratorPaths& paths, std::wstring& command, std::wstring& error) {
    command = quote_command_arg(paths.exe_path) + L" run --data-dir " + quote_command_arg(paths.data_dir);
    if (command.size() > kAutostartCommandMax) {
        error = L"自启命令超过 " + std::to_wstring(kAutostartCommandMax) + L" 字符上限, 拒绝写入";
        command.clear();
        return false;
    }
    error.clear();
    return true;
}

std::string path_utf8(const fs::path& path) {
    const auto u8 = path.u8string();
    return {reinterpret_cast<const char*>(u8.data()), u8.size()};
}

std::string wide_utf8(const std::wstring& text) {
    const int needed = ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                             nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                              out.data(), needed, nullptr, nullptr);
    }
    return out;
}

}  // namespace

OrchestratorCore::OrchestratorCore(OrchestratorPaths paths, OrchestratorDeps deps)
    : paths_(std::move(paths)),
      deps_(std::move(deps)),
      series_(fs::path(paths_.data_dir.empty() ? L"." : paths_.data_dir).append(L"history_traffic.tsv").wstring()),
      flush_policy_(config_.flush_delta_bytes, config_.flush_interval_s,
                    deps_.clock.mono ? deps_.clock.mono : std::function<double()>{}),
      notify_gate_(config_.notify_threshold_bytes) {}

OrchestratorCore::~OrchestratorCore() {
    close();
}

void OrchestratorCore::log(const std::string& level, const std::string& message) const {
    if (deps_.logger) {
        deps_.logger->log(level, message);
    }
}

double wall_now() {
    return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
}

bool OrchestratorCore::load_token(std::string& error) {
    const std::string path = fs::path(paths_.data_dir).append(L"monitor.token").string();
    std::ifstream in(path, std::ios::binary);
    if (in.is_open()) {
        std::ostringstream buf;
        buf << in.rdbuf();
        std::string existing = buf.str();
        while (!existing.empty() && (existing.back() == '\n' || existing.back() == '\r')) {
            existing.pop_back();
        }
        if (!existing.empty()) {
            if (!is_valid_control_token(existing)) {
                error = "monitor.token 格式非法 (需要 43 字符 URL-safe base64), 拒绝复用";
                return false;
            }
            token_ = existing;
            return true;
        }
    }
    token_ = random_token(deps_.token_generator);
    if (!is_valid_control_token(token_)) {
        error = "控制面密钥生成失败: 随机源不可用或 token 格式非法";
        token_.clear();
        return false;
    }
    // 凭据落盘使用当前用户/管理员专属非继承 DACL。
    const auto ec = atomic_write_text_private(fs::path(path).wstring(), token_ + "\n");
    if (ec) {
        error = "控制面密钥生成失败: " + ec.message();
        return false;
    }
    return true;
}

bool OrchestratorCore::load_persisted(std::string& error) {
    std::ifstream in(fs::path(paths_.data_dir).append(L"config.json"), std::ios::binary);
    if (in.is_open()) {
        std::ostringstream buf;
        buf << in.rdbuf();
        try {
            const auto parsed = nlohmann::json::parse(buf.str());
            const auto validated = validate_config(parsed);
            if (!validated.ok) {
                error = "config.json 校验失败: ";
                for (std::size_t i = 0; i < validated.errors.size(); ++i) {
                    if (i > 0) error += "; ";
                    error += validated.errors[i];
                }
                return false;
            }
            config_ = validated.config;
        } catch (const nlohmann::json::parse_error& e) {
            error = std::string("config.json 解析失败: ") + e.what();
            return false;
        }
    }
    const auto loaded_state = load_state(fs::path(paths_.data_dir).append(L"state.json").wstring());
    if (loaded_state.schema_too_new) {
        error = loaded_state.error;
        return false;
    }
    if (loaded_state.ok) {
        state_ = loaded_state.state;
    } else if (!loaded_state.error.empty()) {
        log("WARN", loaded_state.error + " (走降级恢复)");
    }
    const auto loaded_series = series_.load();
    if (loaded_series.schema_too_new || !loaded_series.ok) {
        error = loaded_series.error;
        return false;
    }
    for (const auto& warning : loaded_series.warnings) {
        log("WARN", warning);
    }
    flush_policy_ = FlushPolicy(config_.flush_delta_bytes, config_.flush_interval_s,
                                deps_.clock.mono ? deps_.clock.mono : std::function<double()>{});
    notify_gate_ = NotifyGate(config_.notify_threshold_bytes);
    return true;
}

void OrchestratorCore::release_lock_once() {
    if (lock_acquired_) {
        lock_acquired_ = false;
        if (deps_.lock) {
            deps_.lock->release();
        }
    }
}

bool OrchestratorCore::initialize(std::string& error) {
    if (deps_.lock && !deps_.lock->acquire(error)) {
        return false;
    }
    lock_acquired_ = true;
    if (!load_persisted(error)) {
        release_lock_once();
        return false;
    }
    if (!load_token(error)) {
        release_lock_once();
        return false;
    }
    started_epoch_ = deps_.clock.wall ? deps_.clock.wall() : wall_now();
    const auto started_tp = std::chrono::system_clock::time_point(
        std::chrono::duration_cast<std::chrono::system_clock::duration>(
            std::chrono::duration<double>(started_epoch_)));
    started_at_ = format_local_iso(started_tp);
    if (state_.day.empty()) {
        state_.day = format_local_date(started_tp);
    }
    sampler_ = std::make_unique<Sampler>(
        deps_.clock,
        [this] { return read_nic(); },
        [this] { return query_collector(); },
        [this](const std::string& msg) { log("WARN", msg); });
    push_lan_table_locked();
    if (deps_.registry && !config_.autostart) {
        // F13: 用户已关闭自启时, 清掉曾写入的 HKCU Run 值(防复活)。
        std::wstring reg_error;
        if (!deps_.registry->remove(reg_error)) {
            autostart_error_ = wide_utf8(reg_error);
            log("WARN", "开机自启清理失败: " + autostart_error_);
        }
    } else if (deps_.registry && deps_.autostart_intent && config_.autostart) {
        // D13/D19: 仅携带 --autostart 意图的拉起尝试注册; 命令两段路径分别加引号并转义。
        std::wstring command;
        std::wstring reg_error;
        if (!build_autostart_command(paths_, command, reg_error) ||
            !deps_.registry->write(command, reg_error)) {
            autostart_error_ = wide_utf8(reg_error);
            log("WARN", "开机自启注册失败: " + autostart_error_);
        }
    }
    write_endpoint();
    initialized_ = true;
    return true;
}

LanTablePayload OrchestratorCore::lan_table_payload_locked() const {
    LanTablePayload payload;
    payload.lan_prefixes = config_.lan_prefixes;
    payload.not_lan_prefixes = config_.not_lan_prefixes;
    payload.on_link_as_lan = config_.on_link_as_lan;
    payload.on_link_min_prefix_v4 = config_.on_link_min_prefix_v4;
    payload.on_link_min_prefix_v6 = config_.on_link_min_prefix_v6;
    payload.has_on_link_prefixes = true;
    for (const auto& cidr : on_link_prefixes_) {
        payload.on_link_prefixes.push_back(cidr.to_string());
    }
    return payload;
}

void OrchestratorCore::push_lan_table_locked() {
    if (deps_.nic && config_.on_link_as_lan) {
        const auto report = deps_.nic->on_link_prefixes(config_);
        if (report.status == 0) {
            on_link_prefixes_ = report.prefixes;
        } else {
            log("WARN", "直连前缀读取失败, status=" + std::to_string(report.status));
        }
    } else {
        on_link_prefixes_.clear();
    }
    if (deps_.pipe) {
        std::string error;
        if (!deps_.pipe->set_lan_table(lan_table_payload_locked(), error)) {
            log("WARN", "采集服务内网表下发失败 (不阻断启动): " + error);
        }
    }
}

void OrchestratorCore::set_http_port(const int port) {
    port_ = port;
    write_endpoint();
}

nlohmann::json OrchestratorCore::endpoint_json_locked() const {
    nlohmann::json payload;
    payload["schema"] = kEndpointSchema;
    payload["version"] = build_info().version;
    payload["pid"] = static_cast<std::int64_t>(::GetCurrentProcessId());
    payload["started_at"] = started_at_;
    payload["host"] = config_.http_host;
    payload["port"] = port_;
    payload["data_dir"] = path_utf8(fs::absolute(paths_.data_dir));
    payload["token_path"] = path_utf8(fs::absolute(fs::path(paths_.data_dir).append(L"monitor.token")));
    payload["exe_path"] = path_utf8(fs::absolute(paths_.exe_path));
    bool registered = false;
    if (deps_.registry) {
        std::wstring error;
        registered = deps_.registry->is_registered(error);
    }
    payload["autostart_registered"] = registered;
    payload["autostart_error"] = autostart_error_.empty() ? nlohmann::json(nullptr) : nlohmann::json(autostart_error_);
    return payload;
}

void OrchestratorCore::write_endpoint() {
    std::lock_guard<std::mutex> lock(mutex_);
    const auto ec = atomic_write_text(paths_.endpoint_file, endpoint_json_locked().dump(2, ' ', false) + "\n");
    if (ec) {
        log("WARN", "发现指针写入失败 (不阻断服务): " + ec.message());
    }
}

void OrchestratorCore::patch_endpoint_autostart() {
    // Windows 上必须先关闭读句柄再原子替换, 否则 rename 会被 WinError 5/32 拒绝。
    std::string text;
    {
        std::ifstream in(paths_.endpoint_file, std::ios::binary);
        if (!in.is_open()) {
            return;  // 指针缺失不补写
        }
        std::ostringstream buf;
        buf << in.rdbuf();
        text = buf.str();
    }
    try {
        auto payload = nlohmann::json::parse(text);
        if (!payload.is_object()) {
            return;
        }
        bool registered = false;
        if (deps_.registry) {
            std::wstring error;
            registered = deps_.registry->is_registered(error);
        }
        payload["autostart_registered"] = registered;
        payload["autostart_error"] = nullptr;
        const auto ec = atomic_write_text(paths_.endpoint_file, payload.dump(2, ' ', false) + "\n");
        if (ec) {
            log("WARN", "发现指针 patch 失败: " + ec.message());
        }
    } catch (const nlohmann::json::parse_error&) {
        log("WARN", "发现指针解析失败, patch 跳过");
    }
}

void OrchestratorCore::remove_endpoint() {
    for (int attempt = 0; attempt < 5; ++attempt) {
        std::error_code ec;
        fs::remove(paths_.endpoint_file, ec);
        if (!ec || ec == std::errc::no_such_file_or_directory) {
            return;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    log("WARN", "发现指针删除失败 (可能被外部读者占用)");
}

void OrchestratorCore::persist_state_locked() {
    const auto err = save_state(fs::path(paths_.data_dir).append(L"state.json").wstring(), state_);
    if (!err.empty()) {
        log("ERROR", "state.json 写入失败: " + err);
    }
}

bool OrchestratorCore::save_config_locked(std::string& error) {
    return save_config_locked(config_, error);
}

bool OrchestratorCore::save_config_locked(const Config& config, std::string& error) {
    const auto ec = atomic_write_text(fs::path(paths_.data_dir).append(L"config.json").wstring(),
                                      config_to_json(config).dump(2, ' ', false) + "\n");
    if (ec) {
        error = ec.message();
        return false;
    }
    return true;
}

NicCounters OrchestratorCore::read_nic() {
    NicCounters out;
    if (!deps_.nic) {
        out.ok = false;
        out.error = "no NIC provider";
        return out;
    }
    const auto result = deps_.nic->read(config_);
    out.ok = result.ok;
    out.error = result.error;
    for (const auto& [name, counter] : result.counters) {
        out.counters[name] = counter;
    }
    return out;
}

CollectorQuery OrchestratorCore::query_collector() {
    CollectorQuery out;
    const CollectorRuntimeStatus st = deps_.collector_actions ? deps_.collector_actions->status()
                                                             : CollectorRuntimeStatus{};
    out.installed = st.installed;
    if (!st.installed) {
        out.error = "collector not installed";
        return out;
    }
    if (deps_.pipe) {
        out.ok = deps_.pipe->request_snapshot(out.snapshot, out.error);
        if (!out.ok && !st.last_error.empty()) {
            out.error = st.last_error;
        }
    } else {
        out.error = "pipe client unavailable";
    }
    return out;
}

SampleOutcome OrchestratorCore::sample_once() {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!sampler_) {
        return {};
    }
    const DayRow* existing = series_.find(state_.day);
    const bool imported = existing != nullptr && existing->imported;
    const bool first_notify = !notify_gate_.has_baseline();
    SampleOutcome out = sampler_->sample_once(state_, config_.sample_interval,
                                              config_.sample_rate_warn_bps, imported);
    if (out.day_rolled) {
        const auto err = series_.flush();
        if (!err.empty()) log("ERROR", "切日封存旧日落盘失败: " + err);
        flush_policy_.reset(state_.day_up + state_.day_down);
    }
    for (const auto& warning : out.warnings) {
        log("WARN", warning);
    }
    series_.upsert(out.day_row);
    const std::uint64_t total = state_.day_up + state_.day_down;
    last_flush_total_ = total;
    if (flush_policy_.due(total)) {
        const auto err = series_.flush();
        if (!err.empty()) {
            log("ERROR", "日序列落盘失败: " + err);
        } else {
            flush_policy_.mark_flushed(total);
        }
    }
    persist_state_locked();

    if (notify_gate_.should_emit(total, out.day_rolled, first_notify)) {
        // 推送前强制落盘, 保证订阅者读到权威值。
        const auto err = series_.flush();
        if (!err.empty()) log("ERROR", "通知前置落盘失败: " + err);
        flush_policy_.mark_flushed(total);
        const auto expired = prune_expired_subscribers(state_, deps_.clock.wall ? deps_.clock.wall() : wall_now(),
                                                      config_.lease_ttl_s);
        if (!expired.empty()) {
            persist_state_locked();
        }
        const std::uint64_t event_id = ++state_.last_event_id;
        persist_state_locked();
        NotifyContext ctx;
        ctx.event_id = event_id;
        ctx.day = state_.day;
        ctx.up_bytes = state_.day_up;
        ctx.down_bytes = state_.day_down;
        ctx.wan_up_bytes = state_.wan_available ? state_.day_wan_up : std::nullopt;
        ctx.wan_down_bytes = state_.wan_available ? state_.day_wan_down : std::nullopt;
        ctx.lan_up_bytes = state_.wan_available ? state_.day_lan_up : std::nullopt;
        ctx.lan_down_bytes = state_.wan_available ? state_.day_lan_down : std::nullopt;
        ctx.wan_available = state_.wan_available;
        ctx.ts = deps_.clock.wall ? deps_.clock.wall() : wall_now();
        const auto event = build_notify_event(ctx);
        notify_gate_.mark_emitted(total);
        dispatch_notify(event, config_.notify_timeout_s);
    }
    return out;
}

void OrchestratorCore::dispatch_notify(const nlohmann::json& event, const double timeout_s) {
    struct Target { std::string endpoint; std::string token; };
    std::vector<Target> targets;
    for (const auto& [id, sub] : state_.subscribers) {
        (void)id;
        targets.push_back({sub.endpoint, sub.token});
    }
    if (targets.empty() || !deps_.pusher) {
        return;
    }
    for (auto& target : targets) {
        auto pusher = deps_.pusher;
        std::thread([pusher, target = std::move(target), event, timeout_s]() mutable {
            try {
                std::string error;
                if (!pusher->push(target.endpoint, target.token, event, timeout_s, error)) {
                    // 推送失败不重试, 订阅方靠慢轮询兜底。
                    (void)error;
                }
            } catch (...) {
                // detach 线程绝不能让未捕获异常传播到 std::terminate。
            }
        }).detach();
    }
}

void OrchestratorCore::forced_flush() {
    std::lock_guard<std::mutex> lock(mutex_);
    const auto err = series_.flush();
    if (!err.empty()) log("ERROR", "强制落盘失败: " + err);
    flush_policy_.mark_flushed(last_flush_total_);
    persist_state_locked();
}

void OrchestratorCore::close() {
    if (closing_.exchange(true)) {
        return;
    }
    {
        std::lock_guard<std::mutex> lock(collector_thread_mutex_);
        if (collector_thread_.joinable()) {
            collector_thread_.join();
        }
    }
    log("INFO", "编排层优雅退出");
    // 仅 initialize 成功后才落盘与删指针: 失败路径不得用默认空状态覆写已有数据,
    // 也不得删除另一个运行中实例的 endpoint.json(F9/F10)。
    if (initialized_) {
        forced_flush();
        remove_endpoint();
    }
    release_lock_once();
}

Config OrchestratorCore::config() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return config_;
}

State OrchestratorCore::state() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return state_;
}

nlohmann::json OrchestratorCore::status_locked() {
    const std::uint64_t total = state_.day_up + state_.day_down;
    nlohmann::json out;
    out["ok"] = true;
    out["day"] = state_.day;
    out["day_up_bytes"] = state_.day_up;
    out["day_down_bytes"] = state_.day_down;
    out["day_total_bytes"] = total;
    auto put_opt = [&](const char* key, const std::optional<std::uint64_t>& value) {
        out[key] = value.has_value() ? nlohmann::json(*value) : nlohmann::json(nullptr);
    };
    put_opt("day_wan_up_bytes", state_.day_wan_up);
    put_opt("day_wan_down_bytes", state_.day_wan_down);
    put_opt("day_lan_up_bytes", state_.day_lan_up);
    put_opt("day_lan_down_bytes", state_.day_lan_down);
    out["wan_available"] = state_.wan_available;
    out["wan_unavailable_reason"] = state_.wan_unavailable_reason.empty()
                                        ? nlohmann::json(nullptr)
                                        : nlohmann::json(state_.wan_unavailable_reason);
    out["gap_count"] = state_.day_gap_count;
    out["gap_seconds"] = state_.day_gap_seconds;
    out["last_event_id"] = state_.last_event_id;
    out["subscriber_count"] = state_.subscribers.size();
    out["lease_ttl_s"] = config_.lease_ttl_s;
    out["heartbeat_interval_s"] = config_.heartbeat_interval_s;
    out["sample_interval"] = config_.sample_interval;
    out["http_host"] = config_.http_host;
    out["http_port"] = port_;
    out["paths"] = {
        {"dat", series_.path()},
        {"state", path_utf8(fs::path(paths_.data_dir).append(L"state.json"))},
        {"config", path_utf8(fs::path(paths_.data_dir).append(L"config.json"))},
        {"token", path_utf8(fs::path(paths_.data_dir).append(L"monitor.token"))},
    };
    out["config"] = config_to_json(config_);
    out["last_spike"] = nullptr;
    const double now = deps_.clock.wall ? deps_.clock.wall() : wall_now();
    out["uptime_s"] = std::round(std::max(0.0, now - started_epoch_) * 1000.0) / 1000.0;

    CollectorRuntimeStatus st = deps_.collector_actions ? deps_.collector_actions->status()
                                                       : CollectorRuntimeStatus{};
    st.events_lost = state_.collector.events_lost;
    st.parse_failures = state_.collector.parse_failures;
    if (st.last_error.empty()) {
        st.last_error = state_.collector.last_error;
    }
    nlohmann::json collector;
    collector["installed"] = st.installed;
    collector["running"] = st.running;
    collector["version"] = st.version;
    collector["protocol_version"] = st.protocol_version;
    collector["events_lost"] = st.events_lost;
    collector["parse_failures"] = st.parse_failures;
    collector["last_action"] = st.last_action;
    collector["last_action_result"] = st.last_action_result;
    collector["last_action_error"] = st.last_action_error;
    collector["last_error"] = st.last_error;
    out["collector"] = std::move(collector);
    return out;
}

void OrchestratorCore::prune_leases() {
    std::lock_guard<std::mutex> lock(mutex_);
    const auto expired = prune_expired_subscribers(state_, deps_.clock.wall ? deps_.clock.wall() : wall_now(),
                                                  config_.lease_ttl_s);
    if (!expired.empty()) {
        persist_state_locked();
    }
}

ControlResponse OrchestratorCore::status() {
    std::lock_guard<std::mutex> lock(mutex_);
    return {200, status_locked()};
}

ControlResponse OrchestratorCore::put_config(const nlohmann::json& body) {
    if (!body.is_object() || !body.contains("config") || !body["config"].is_object()) {
        return {400, {{"error", "配置载荷必须是 {\"config\": {...}}"}}};
    }
    const auto validated = validate_config(body["config"]);
    if (!validated.ok) {
        return {400, {{"ok", false}, {"errors", validated.errors}}};
    }
    std::lock_guard<std::mutex> lock(mutex_);
    const Config previous = config_;
    std::string error;
    // 先写盘, 成功后再提交内存 config_(F14); 不满足时内存与磁盘都不漂移。
    if (!save_config_locked(validated.config, error)) {
        return {500, {{"error", "配置落盘失败: " + error}}};
    }
    auto rollback = [&](const std::string& message) {
        config_ = previous;
        std::string ignored;
        save_config_locked(previous, ignored);
        return ControlResponse{500, {{"error", message}}};
    };
    config_ = validated.config;
    if (deps_.registry) {
        std::wstring command;
        std::wstring reg_error;
        const bool ok = config_.autostart
                            ? (build_autostart_command(paths_, command, reg_error) &&
                               deps_.registry->write(command, reg_error))
                            : deps_.registry->remove(reg_error);
        if (!ok) {
            return rollback("自启状态同步失败: " + wide_utf8(reg_error));
        }
        autostart_error_.clear();
    }
    flush_policy_ = FlushPolicy(config_.flush_delta_bytes, config_.flush_interval_s,
                                deps_.clock.mono ? deps_.clock.mono : std::function<double()>{});
    notify_gate_.set_threshold(config_.notify_threshold_bytes);
    push_lan_table_locked();
    log("INFO", "配置热重载完成");
    return {200, {{"ok", true}, {"config", config_to_json(config_)}}};
}

ControlResponse OrchestratorCore::subscribe(const nlohmann::json& body) {
    if (!body.is_object()) {
        return {400, {{"error", "订阅载荷必须是 JSON 对象"}}};
    }
    const std::string endpoint = json_str(body, "endpoint");
    const std::string token = json_str(body, "token");
    if (!valid_subscribe_endpoint(endpoint)) {
        return {400, {{"error", "endpoint 必须是带主机名的 http(s) URL"}}};
    }
    if (token.empty()) {
        return {400, {{"error", "token 必须是非空字符串"}}};
    }
    std::lock_guard<std::mutex> lock(mutex_);
    const double now = deps_.clock.wall ? deps_.clock.wall() : wall_now();
    (void)prune_expired_subscribers(state_, now, config_.lease_ttl_s);
    const std::string id = random_token(deps_.token_generator).substr(0, 16);
    state_.subscribers[id] = Subscriber{endpoint, token, now};
    persist_state_locked();
    return {200, {{"ok", true}, {"id", id}, {"lease_ttl_s", config_.lease_ttl_s},
                  {"heartbeat_interval_s", config_.heartbeat_interval_s}}};
}

ControlResponse OrchestratorCore::heartbeat(const nlohmann::json& body) {
    const std::string id = body.is_object() ? json_str(body, "id") : std::string{};
    if (id.empty()) {
        return {400, {{"error", "id 必须是非空字符串"}}};
    }
    std::lock_guard<std::mutex> lock(mutex_);
    const auto it = state_.subscribers.find(id);
    if (it == state_.subscribers.end()) {
        return {404, {{"error", "unknown subscriber id"}}};
    }
    it->second.last_heartbeat = deps_.clock.wall ? deps_.clock.wall() : wall_now();
    persist_state_locked();
    return {200, {{"ok", true}, {"lease_ttl_s", config_.lease_ttl_s}, {"expires_in_s", config_.lease_ttl_s}}};
}

ControlResponse OrchestratorCore::unsubscribe(const nlohmann::json& body) {
    const std::string id = body.is_object() ? json_str(body, "id") : std::string{};
    if (id.empty()) {
        return {400, {{"error", "id 必须是非空字符串"}}};
    }
    std::lock_guard<std::mutex> lock(mutex_);
    if (state_.subscribers.erase(id) == 0) {
        return {404, {{"error", "unknown subscriber id"}}};
    }
    persist_state_locked();
    return {200, {{"ok", true}}};
}

ControlResponse OrchestratorCore::autostart(const nlohmann::json& body) {
    const std::string action = body.is_object() ? json_str(body, "action") : std::string{};
    if (action != "install" && action != "uninstall") {
        return {400, {{"error", "action 必须是 install 或 uninstall"}}};
    }
    if (!deps_.registry) {
        return {501, {{"error", "当前平台不支持开机自启"}}};
    }
    std::wstring error;
    std::wstring command;
    const bool ok = action == "install"
                        ? (build_autostart_command(paths_, command, error) &&
                           deps_.registry->write(command, error))
                        : deps_.registry->remove(error);
    if (!ok) {
        return {500, {{"error", wide_utf8(error)}}};
    }
    {
        std::lock_guard<std::mutex> lock(mutex_);
        config_.autostart = (action == "install");
        std::string save_error;
        if (!save_config_locked(save_error)) {
            return {500, {{"error", "自启意图落盘失败: " + save_error}}};
        }
        autostart_error_.clear();
    }
    patch_endpoint_autostart();
    return {200, {{"ok", true}, {"action", action}, {"message", "ok"}}};
}

ControlResponse OrchestratorCore::shutdown() {
    request_stop();
    return {200, {{"ok", true}, {"message", "正在停止 global-traffic-monitor-cpp"}}};
}

void OrchestratorCore::dispatch_collector_action(std::string action) {
    std::lock_guard<std::mutex> lock(collector_thread_mutex_);
    if (collector_thread_.joinable()) {
        collector_thread_.join();
    }
    auto core = this;
    collector_thread_ = std::thread([core, action = std::move(action)]() mutable {
        std::string error;
        bool ok = false;
        const std::string hash = core->deps_.collector_actions
                                     ? core->deps_.collector_actions->exe_sha256() : std::string{};
        if (hash.empty()) {
            error = "提权前核对 exe 哈希失败 (拒绝提权)";
            if (core->deps_.collector_actions) {
                core->deps_.collector_actions->record_action_failure(action, error);
            }
        } else if (core->deps_.collector_actions) {
            if (action == "install") ok = core->deps_.collector_actions->install(error);
            else if (action == "upgrade") ok = core->deps_.collector_actions->upgrade(error);
            else if (action == "uninstall") ok = core->deps_.collector_actions->uninstall(error);
        } else {
            error = "采集服务动作不可用";
        }
        core->log(ok ? "INFO" : "ERROR",
                  "采集服务动作 " + action + (ok ? " 成功" : " 失败: " + error));
        // 结果写回由 ICollectorActions 实现持有; 这里仅记日志, 状态经 GET /status 轮询。
        (void)core;
    });
}

ControlResponse OrchestratorCore::collector_action(const nlohmann::json& body) {
    const std::string action = body.is_object() ? json_str(body, "action") : std::string{};
    if (action != "install" && action != "upgrade" && action != "uninstall") {
        return {400, {{"error", "action 必须是 install、upgrade 或 uninstall"}}};
    }
    if (!deps_.collector_actions) {
        return {501, {{"error", "采集服务动作不可用"}}};
    }
    dispatch_collector_action(action);
    return {202, {{"ok", true}, {"action", action}, {"status", "accepted"}}};
}

ControlResponse OrchestratorCore::import_rows(const nlohmann::json& body) {
    if (!body.is_object() || !body.contains("rows") || !body["rows"].is_array()) {
        return {400, {{"error", "导入载荷必须是 {\"rows\": [...]} 且 rows 为数组"}}};
    }
    std::vector<ImportRow> rows;
    for (const auto& item : body["rows"]) {
        if (!item.is_object() || !item.contains("date") || !item["date"].is_string() ||
            !item.contains("up_bytes") || !item.contains("down_bytes") ||
            !item["up_bytes"].is_number_unsigned() || !item["down_bytes"].is_number_unsigned()) {
            return {400, {{"error", "每行必须含 date、up_bytes、down_bytes (非负整数)"}}};
        }
        rows.push_back({item["date"].get<std::string>(),
                        item["up_bytes"].get<std::uint64_t>(),
                        item["down_bytes"].get<std::uint64_t>()});
    }
    std::lock_guard<std::mutex> lock(mutex_);
    const std::string today = format_local_date(std::chrono::system_clock::time_point(
        std::chrono::duration_cast<std::chrono::system_clock::duration>(
            std::chrono::duration<double>(deps_.clock.wall ? deps_.clock.wall() : wall_now()))));
    const auto result = merge_import(series_, state_, rows, today);
    if (!result.ok) {
        return {400, {{"ok", false}, {"errors", result.errors}}};
    }
    const auto err = series_.flush();
    if (!err.empty()) log("ERROR", "导入后日序列落盘失败: " + err);
    persist_state_locked();
    return {200, {{"ok", true},
                  {"added_days", result.added_days},
                  {"skipped_existing_days", result.skipped_existing_days},
                  {"rejected_rows", result.rejected_rows},
                  {"today_topup_up", result.today_topup_up},
                  {"today_topup_down", result.today_topup_down},
                  {"today_topup_applied", result.today_topup_applied},
                  {"warnings", result.warnings}}};
}

}  // namespace gtm::orch
