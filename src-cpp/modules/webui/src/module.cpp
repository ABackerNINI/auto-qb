#include "auto_qb/webui/module.hpp"

#include <algorithm>
#include <chrono>
#include <cctype>
#include <cstdint>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <random>
#include <regex>
#include <set>
#include <sstream>
#include <utility>

#include "auto_qb/version.hpp"

namespace auto_qb::webui {
namespace fs = std::filesystem;
namespace {

double monotonic_now() {
    return std::chrono::duration<double>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
    return value;
}

std::string host_part(const std::string& host_header) {
    std::string host = lower_ascii(host_header);
    if (host.rfind("http://", 0) == 0) host.erase(0, 7);
    if (host.rfind("https://", 0) == 0) host.erase(0, 8);
    const auto path = host.find('/');
    if (path != std::string::npos) host.resize(path);
    if (!host.empty() && host.front() == '[') {
        const auto close = host.find(']');
        if (close != std::string::npos) return host.substr(1, close - 1);
    }
    const auto colon = host.find(':');
    if (colon != std::string::npos && host.find(':', colon + 1) == std::string::npos) {
        return host.substr(0, colon);
    }
    return host;
}

bool origin_host_matches(const std::string& origin, const std::string& host) {
    const std::string http_prefix = "http://";
    const std::string https_prefix = "https://";
    std::string rest;
    if (origin.rfind(http_prefix, 0) == 0) {
        rest = origin.substr(http_prefix.size());
    } else if (origin.rfind(https_prefix, 0) == 0) {
        rest = origin.substr(https_prefix.size());
    } else {
        return false;
    }
    const auto slash = rest.find('/');
    if (slash != std::string::npos) rest = rest.substr(0, slash);
    return lower_ascii(rest) == lower_ascii(host);
}

std::string percent_decode(const std::string& value) {
    std::string out;
    out.reserve(value.size());
    for (std::size_t i = 0; i < value.size(); ++i) {
        if (value[i] == '%' && i + 2 < value.size() &&
            std::isxdigit(static_cast<unsigned char>(value[i + 1])) &&
            std::isxdigit(static_cast<unsigned char>(value[i + 2]))) {
            const auto hex = [](char ch) -> int {
                if (ch >= '0' && ch <= '9') return ch - '0';
                if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
                return ch - 'A' + 10;
            };
            out.push_back(static_cast<char>(
                hex(value[i + 1]) * 16 + hex(value[i + 2])));
            i += 2;
        } else {
            out.push_back(value[i]);
        }
    }
    return out;
}

std::optional<int> parse_integer(const std::string& text) {
    if (text.empty()) return std::nullopt;
    std::size_t used = 0;
    int value = 0;
    try {
        value = std::stoi(text, &used, 10);
    } catch (...) {
        return std::nullopt;
    }
    if (used != text.size()) return std::nullopt;
    return value;
}

std::string regex_escape(const std::string& value) {
    static const std::set<char> kSpecial = {
        '.', '\\', '*', '+', '?', '(', ')', '[', ']', '{', '}',
        '^', '$', '|', '/'};
    std::string escaped;
    escaped.reserve(value.size() * 2);
    for (const char ch : value) {
        if (kSpecial.count(ch)) escaped.push_back('\\');
        escaped.push_back(ch);
    }
    return escaped;
}

std::vector<std::string> read_log_tail(const std::string& path) {
    std::ifstream input(path, std::ios::binary);
    if (!input) return {};
    input.seekg(0, std::ios::end);
    const std::streamoff size =
        static_cast<std::streamoff>(input.tellg());
    if (size < 0) return {};
    const std::streamoff offset =
        std::max<std::streamoff>(0, size - 256 * 1024);
    input.clear();
    input.seekg(offset, std::ios::beg);
    std::string content((std::istreambuf_iterator<char>(input)),
                        std::istreambuf_iterator<char>());

    std::vector<std::string> lines;
    std::size_t start = 0;
    while (start <= content.size()) {
        const std::size_t end = content.find('\n', start);
        std::string line = content.substr(
            start, end == std::string::npos ? std::string::npos : end - start);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.find_first_not_of(" \t\r\n") != std::string::npos) {
            lines.push_back(std::move(line));
        }
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return lines;
}

std::regex log_level_regex(const std::string& format) {
    static const std::regex field(
        R"(%\((\w+)\)([-+#0 ]*\d*(?:\.\d+)?)?([diouxXeEfFgGcrsa]))");
    std::string pattern = "^";
    std::size_t pos = 0;
    bool saw_level = false;
    for (std::sregex_iterator it(format.begin(), format.end(), field), end;
         it != end; ++it) {
        const std::smatch& match = *it;
        std::string literal = format.substr(pos, match.position() - pos);
        std::string unescaped;
        for (std::size_t i = 0; i < literal.size(); ++i) {
            if (literal[i] == '%' && i + 1 < literal.size() &&
                literal[i + 1] == '%') {
                unescaped.push_back('%');
                ++i;
            } else {
                unescaped.push_back(literal[i]);
            }
        }
        pattern += regex_escape(unescaped);
        const std::string name = match[1].str();
        const std::string conversion = match[3].str();
        if (name == "levelname") {
            saw_level = true;
            pattern += R"(([A-Za-z]+) *)";
        } else if (name == "message") {
            pattern += ".*";
        } else if (conversion == "d" || conversion == "i" ||
                   conversion == "o" || conversion == "u" ||
                   conversion == "x" || conversion == "X") {
            pattern += R"(\d+)";
        } else {
            pattern += ".*?";
        }
        pos = static_cast<std::size_t>(match.position()) + match.length();
    }
    std::string suffix = format.substr(pos);
    std::string unescaped;
    for (std::size_t i = 0; i < suffix.size(); ++i) {
        if (suffix[i] == '%' && i + 1 < suffix.size() &&
            suffix[i + 1] == '%') {
            unescaped.push_back('%');
            ++i;
        } else {
            unescaped.push_back(suffix[i]);
        }
    }
    pattern += regex_escape(unescaped) + "$";
    if (!saw_level) return std::regex();
    return std::regex(pattern);
}

std::pair<std::vector<std::string>, std::string> filter_log_lines(
    const std::string& format,
    const std::vector<std::string>& lines,
    const std::string& requested_level) {
    const std::string level = lower_ascii(requested_level);
    if (level.empty()) return {lines, {}};

    std::regex rx;
    try {
        rx = log_level_regex(format);
    } catch (const std::regex_error&) {
        return {lines,
                "当前日志格式无法解析, 无法按等级过滤(已显示全部级别)"};
    }
    if (rx.mark_count() == 0) {
        return {lines,
                "当前日志格式未含 %(levelname)s, 无法按等级过滤(已显示全部级别)"};
    }

    std::vector<std::string> kept;
    bool matched_any = false;
    bool keep = false;
    for (const std::string& line : lines) {
        std::smatch match;
        if (std::regex_match(line, match, rx)) {
            matched_any = true;
            keep = lower_ascii(match[1].str()) == level;  // NOLINT
        }
        if (keep) kept.push_back(line);
    }
    if (!matched_any && !lines.empty()) {
        return {lines,
                "已存的日志行与当前日志格式不符, 无法按等级过滤(已显示全部级别)"};
    }
    return {kept, {}};
}

std::string content_type_for(const std::string& path) {
    const auto dot = path.find_last_of('.');
    if (dot == std::string::npos) return "application/octet-stream";
    const std::string ext = lower_ascii(path.substr(dot));
    if (ext == ".html" || ext == ".htm") return "text/html; charset=utf-8";
    if (ext == ".js" || ext == ".mjs") return "text/javascript; charset=utf-8";
    if (ext == ".css") return "text/css; charset=utf-8";
    if (ext == ".json" || ext == ".map")
        return "application/json; charset=utf-8";
    if (ext == ".svg") return "image/svg+xml";
    if (ext == ".png") return "image/png";
    if (ext == ".jpg" || ext == ".jpeg") return "image/jpeg";
    if (ext == ".gif") return "image/gif";
    if (ext == ".webp") return "image/webp";
    if (ext == ".ico") return "image/x-icon";
    if (ext == ".woff") return "font/woff";
    if (ext == ".woff2") return "font/woff2";
    if (ext == ".ttf") return "font/ttf";
    if (ext == ".txt" || ext == ".md") return "text/plain; charset=utf-8";
    return "application/octet-stream";
}

std::string http_last_modified(const std::filesystem::file_time_type& time) {
    const auto system_time =
        std::chrono::time_point_cast<std::chrono::system_clock::duration>(
            time - std::filesystem::file_time_type::clock::now() +
            std::chrono::system_clock::now());
    std::time_t raw = std::chrono::system_clock::to_time_t(system_time);
    std::tm broken{};
#if defined(_WIN32)
    gmtime_s(&broken, &raw);
#else
    gmtime_r(&raw, &broken);
#endif
    char buffer[64]{};
    std::strftime(buffer, sizeof(buffer), "%a, %d %b %Y %H:%M:%S GMT",
                  &broken);
    return buffer;
}

bool is_static_version_asset(const fs::path& path) {
    const std::string extension = lower_ascii(path.extension().string());
    return extension == ".js" || extension == ".html" ||
           extension == ".css" || extension == ".png";
}

std::string compute_static_fingerprint(const fs::path& base) {
    std::error_code ec;
    if (!fs::is_directory(base, ec)) return {};

    std::vector<std::pair<std::string, std::string>> entries;
    fs::recursive_directory_iterator iterator(
        base, fs::directory_options::skip_permission_denied, ec);
    const fs::recursive_directory_iterator end;
    if (ec) return {};

    for (const auto& entry : iterator) {
        if (!entry.is_regular_file(ec) || !is_static_version_asset(entry.path())) {
            continue;
        }
        std::ifstream input(entry.path(), std::ios::binary);
        if (!input) continue;
        std::string content((std::istreambuf_iterator<char>(input)),
                            std::istreambuf_iterator<char>());
        const fs::path relative = fs::relative(entry.path(), base, ec);
        if (ec || relative.empty()) continue;
        entries.emplace_back(relative.generic_string(), std::move(content));
    }

    std::sort(entries.begin(), entries.end(),
              [](const auto& left, const auto& right) {
                  return left.first < right.first;
              });

    // Deterministic 64-bit FNV-1a content fingerprint.  The length-prefixed
    // path/content framing avoids ambiguous concatenations; the exact hash
    // algorithm need not match Python's SHA-256 as long as content changes
    // change the version and identical trees produce the same token.
    std::uint64_t hash = 1469598103934665603ULL;
    auto update_byte = [&](unsigned char byte) {
        hash ^= static_cast<std::uint64_t>(byte);
        hash *= 1099511628211ULL;
    };
    auto update_bytes = [&](const std::string& value) {
        for (const unsigned char byte : value) update_byte(byte);
    };
    auto update_length = [&](std::uint64_t length) {
        for (int shift = 56; shift >= 0; shift -= 8) {
            update_byte(static_cast<unsigned char>(length >> shift));
        }
    };

    for (const auto& [relative_path, content] : entries) {
        update_length(relative_path.size());
        update_bytes(relative_path);
        update_length(content.size());
        update_bytes(content);
    }

    std::ostringstream hex;
    hex << std::hex << std::setw(16) << std::setfill('0') << hash;
    return hex.str();
}

}  // namespace

EventBus::EventBus(std::size_t max_queue) : max_queue_(max_queue == 0 ? 200 : max_queue) {}

std::uint64_t EventBus::subscribe() {
    const auto id = next_id_.fetch_add(1, std::memory_order_relaxed);
    auto subscription = std::make_shared<Subscription>();
    std::lock_guard<std::mutex> lock(map_mutex_);
    subscribers_[id] = std::move(subscription);
    return id;
}

void EventBus::unsubscribe(std::uint64_t id) {
    std::shared_ptr<Subscription> subscription;
    {
        std::lock_guard<std::mutex> lock(map_mutex_);
        auto it = subscribers_.find(id);
        if (it == subscribers_.end()) return;
        subscription = std::move(it->second);
        subscribers_.erase(it);
    }
    std::lock_guard<std::mutex> lock(subscription->mutex);
    subscription->closed = true;
    subscription->cv.notify_all();
}

std::size_t EventBus::publish(const std::string& type,
                              const contracts::WebJson& payload) {
    contracts::WebJson envelope;
    envelope["type"] = type;
    envelope["payload"] = payload;

    std::vector<std::shared_ptr<Subscription>> targets;
    {
        std::lock_guard<std::mutex> lock(map_mutex_);
        targets.reserve(subscribers_.size());
        for (const auto& [id, subscription] : subscribers_) {
            targets.push_back(subscription);
        }
    }

    std::size_t delivered = 0;
    for (const auto& subscription : targets) {
        std::lock_guard<std::mutex> lock(subscription->mutex);
        if (subscription->closed) continue;
        if (subscription->events.size() >= max_queue_) {
            dropped_.fetch_add(1, std::memory_order_relaxed);
            continue;
        }
        subscription->events.push(envelope);
        subscription->cv.notify_all();
        ++delivered;
    }
    return delivered;
}

std::optional<contracts::WebJson> EventBus::wait_for(
    std::uint64_t id, double timeout_seconds) {
    std::shared_ptr<Subscription> subscription;
    {
        std::lock_guard<std::mutex> lock(map_mutex_);
        auto it = subscribers_.find(id);
        if (it == subscribers_.end()) return std::nullopt;
        subscription = it->second;
    }

    std::unique_lock<std::mutex> lock(subscription->mutex);
    subscription->cv.wait_for(
        lock, std::chrono::duration<double>(timeout_seconds),
        [&] { return subscription->closed || !subscription->events.empty(); });
    if (subscription->events.empty()) return std::nullopt;
    contracts::WebJson event = std::move(subscription->events.front());
    subscription->events.pop();
    return event;
}

void EventBus::close() {
    std::vector<std::shared_ptr<Subscription>> targets;
    {
        std::lock_guard<std::mutex> lock(map_mutex_);
        targets.reserve(subscribers_.size());
        for (const auto& [id, subscription] : subscribers_) targets.push_back(subscription);
        subscribers_.clear();
    }
    for (const auto& subscription : targets) {
        std::lock_guard<std::mutex> lock(subscription->mutex);
        subscription->closed = true;
        subscription->cv.notify_all();
    }
}

void EventBus::reset() {
    std::lock_guard<std::mutex> lock(map_mutex_);
    subscribers_.clear();
    dropped_.store(0, std::memory_order_relaxed);
}

CommandQueue::CommandQueue(double now) : fallback_now_(now) {}

std::string CommandQueue::submit(const std::string& type,
                                 const contracts::WebJson& payload,
                                 double now) {
    if (now == 0.0) now = monotonic_now();
    const std::string id = "cmd-" +
                           std::to_string(next_id_.fetch_add(1, std::memory_order_relaxed));
    contracts::WebCommand command;
    command.id = id;
    command.type = type;
    command.payload = payload;
    command.enqueued_at = now;

    std::lock_guard<std::mutex> lock(mutex_);
    pending_order_.push_back(id);
    pending_[id] = std::move(command);
    contracts::WebCommandResult result;
    result.id = id;
    result.status = "queued";
    result.updated_at = now;
    results_[id] = std::move(result);
    return id;
}

std::optional<contracts::WebCommand> CommandQueue::take_pending() {
    std::lock_guard<std::mutex> lock(mutex_);
    while (!pending_order_.empty()) {
        const std::string id = pending_order_.front();
        pending_order_.pop_front();
        auto it = pending_.find(id);
        if (it == pending_.end()) continue;
        contracts::WebCommand command = std::move(it->second);
        pending_.erase(it);
        return command;
    }
    return std::nullopt;
}

void CommandQueue::complete(const std::string& id,
                           const contracts::WebJson& result,
                           const std::string& error,
                           double now) {
    if (now == 0.0) now = monotonic_now();
    std::lock_guard<std::mutex> lock(mutex_);
    pending_.erase(id);
    contracts::WebCommandResult stored;
    stored.id = id;
    stored.result = result;
    stored.error = error;
    stored.status = error.empty() ? "completed" : "failed";
    stored.updated_at = now;
    results_[id] = std::move(stored);
}

contracts::WebCommandResult CommandQueue::result_for(const std::string& id) const {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = results_.find(id);
    if (it != results_.end()) return it->second;
    contracts::WebCommandResult pending;
    pending.id = id;
    pending.status = "pending";
    return pending;
}

StaticWebReadModel::StaticWebReadModel(contracts::WebJson state,
                                       contracts::WebJson config_tree,
                                       contracts::WebJson system)
    : state_(std::move(state)),
      config_tree_(std::move(config_tree)),
      system_(std::move(system)) {}

contracts::WebJson StaticWebReadModel::state_snapshot() { return state_; }
std::int64_t StaticWebReadModel::state_revision() {
    if (revision_explicit_) return revision_;
    if (state_.contains("rid") && state_.at("rid").is_number_integer()) {
        return state_.at("rid").get<std::int64_t>();
    }
    if (state_.contains("status") && state_.at("status").is_object() &&
        state_.at("status").contains("search_rev") &&
        state_.at("status").at("search_rev").is_number_integer()) {
        return state_.at("status").at("search_rev").get<std::int64_t>();
    }
    if (state_.contains("state_version") &&
        state_.at("state_version").is_number_integer()) {
        return state_.at("state_version").get<std::int64_t>();
    }
    return revision_;
}
void StaticWebReadModel::invalidate_state() {
    revision_explicit_ = false;
    ++revision_;
}
contracts::WebJson StaticWebReadModel::public_config() {
    contracts::WebJson response;
    response["web"]["skip_local_verify"] = false;
    return response;
}
contracts::WebJson StaticWebReadModel::config_tree() { return config_tree_; }
contracts::WebJson StaticWebReadModel::system_info() { return system_; }

void StaticWebReadModel::set_state(contracts::WebJson state) {
    state_ = std::move(state);
    if (!revision_explicit_) ++revision_;
}
void StaticWebReadModel::set_state_revision(std::int64_t revision) {
    revision_ = revision;
    revision_explicit_ = true;
}
void StaticWebReadModel::set_config_tree(contracts::WebJson tree) {
    config_tree_ = std::move(tree);
}
void StaticWebReadModel::set_system_info(contracts::WebJson system) {
    system_ = std::move(system);
}

WebuiModule::WebuiModule(contracts::WebConfigView config,
                         std::shared_ptr<contracts::WebReadModelPort> read_model,
                         std::shared_ptr<contracts::WebCommandPort> commands,
                         WebRuntimeOptions options,
                         contracts::WebHttpServerFactory http_factory)
    : config_(std::move(config)),
      options_(std::move(options)),
      read_model_(std::move(read_model)),
      commands_(std::move(commands)),
      http_factory_(std::move(http_factory)),
      events_(options_.event_queue_max),
      version_(auto_qb::kVersion),
      state_tracker_(std::make_unique<StateDeltaTracker>()) {
    monotonic_now_ = options_.monotonic_clock
                         ? std::move(options_.monotonic_clock)
                         : [] { return monotonic_now(); };
    if (options_.event_keepalive_seconds <= 0.0) {
        options_.event_keepalive_seconds = 5.0;
    }
    if (options_.event_ticket_ttl_seconds <= 0.0) {
        options_.event_ticket_ttl_seconds = 30.0;
    }
    if (!read_model_) {
        auto static_model = std::make_shared<StaticWebReadModel>();
        static_model->set_state({});
        static_model->set_config_tree({});
        static_model->set_system_info({});
        read_model_ = std::move(static_model);
    }
    if (!commands_) {
        owned_commands_ = std::make_shared<CommandQueue>();
        commands_ = owned_commands_;
    }
    if (!options_.static_dir.empty()) {
        static_version_ = compute_static_fingerprint(options_.static_dir);
    }
}

WebuiModule::~WebuiModule() { stop(); }

const char* WebuiModule::module_name() { return "webui"; }

WebStartResult WebuiModule::start(bool dry_run) {
    if (running()) return {true, port(), {}};
    if (dry_run || !config_.enabled) {
        return {true, 0, {}};
    }

    stopping_.store(false);
    events_.reset();

    if (!http_factory_) {
        return {false, 0, "WebUI HTTP transport is not configured"};
    }
    server_ = http_factory_(config_.host, config_.port);
    if (!server_) {
        return {false, 0, "WebUI HTTP transport factory returned a null server"};
    }
    server_->set_payload_limit(options_.command_payload_limit);
    server_->set_read_timeout_seconds(30.0);
    server_->set_auth_guard(
        [this](const contracts::HttpRequest& request) { return authorize(request); });
    register_routes();

    std::string error;
    if (!server_->start(error)) {
        server_.reset();
        return {false, 0, error};
    }
    return {true, server_->port(), {}};
}

void WebuiModule::stop() {
    stopping_.store(true);
    events_.close();
    if (server_) server_->stop();
    server_.reset();
}

bool WebuiModule::running() const { return server_ && server_->running(); }
int WebuiModule::port() const { return server_ ? server_->port() : 0; }

WebConfigApplyResult WebuiModule::apply_config(
    const contracts::WebConfigView& next) {
    WebConfigApplyResult result;
    result.changed =
        config_.enabled != next.enabled || config_.host != next.host ||
        config_.port != next.port || config_.token != next.token ||
        config_.skip_local_verify != next.skip_local_verify ||
        config_.skip_check_menu != next.skip_check_menu ||
        config_.ctx_menu_json != next.ctx_menu_json;
    result.restart_required =
        config_.host != next.host || config_.port != next.port ||
        config_.enabled != next.enabled;

    const bool should_run = next.enabled;
    config_ = next;
    if (!result.changed) return result;

    try {
        options_.ctx_menu = contracts::WebJson::parse(
            config_.ctx_menu_json.empty() ? "null" : config_.ctx_menu_json);
    } catch (const std::exception&) {
        options_.ctx_menu = nullptr;
    }

    if (result.restart_required) {
        stop();
        if (should_run) {
            const WebStartResult started = start(false);
            if (!started.ok) {
                result.error = started.error;
                return result;
            }
        }
    }
    return result;
}

void WebuiModule::set_config_view(
    const std::shared_ptr<const contracts::ConfigView>& config) {
    if (!config) return;
    config_ = config->web;
    if (read_model_) read_model_->set_config(config);
    try {
        options_.ctx_menu =
            contracts::WebJson::parse(config_.ctx_menu_json.empty()
                                          ? "null"
                                          : config_.ctx_menu_json);
    } catch (const std::exception&) {
        options_.ctx_menu = nullptr;
    }
}

void WebuiModule::invalidate_read_model() {
    if (read_model_) read_model_->invalidate_state();
    std::lock_guard<std::mutex> lock(state_mutex_);
    state_cache_.clear();
    state_lru_.clear();
    cached_state_revision_ = -1;
    if (state_tracker_) state_tracker_->reset(-1, contracts::WebJson::object());
}

void WebuiModule::set_runtime_flags(bool qb_traffic_enabled,
                                   bool relocate_enabled,
                                   const contracts::WebJson& ctx_menu) {
    options_.qb_traffic_enabled = qb_traffic_enabled;
    options_.relocate_enabled = relocate_enabled;
    options_.ctx_menu = ctx_menu;
}

void WebuiModule::set_monotonic_clock(std::function<double()> now) {
    if (now) monotonic_now_ = std::move(now);
}

void WebuiModule::set_config_preview_handler(
    std::function<contracts::HttpResponse(const contracts::HttpRequest&)>
        handler) {
    options_.config_preview_handler = std::move(handler);
}

void WebuiModule::set_log_sources(std::string file_path,
                                  std::string format) {
    options_.log_file_path = std::move(file_path);
    options_.log_format = std::move(format);
}

void WebuiModule::set_static_dir(std::string directory) {
    options_.static_dir = std::move(directory);
    static_version_ = compute_static_fingerprint(options_.static_dir);
}

void WebuiModule::publish_event(const std::string& type,
                                const contracts::WebJson& payload) {
    events_.publish(type, payload);
}

std::string WebuiModule::issue_event_ticket(double ttl_seconds) {
    constexpr std::size_t kMaxTickets = 64;
    const double now = monotonic_now_ ? monotonic_now_() : monotonic_now();
    std::lock_guard<std::mutex> lock(ticket_mutex_);
    for (auto it = tickets_.begin(); it != tickets_.end();) {
        if (it->second <= now) it = tickets_.erase(it);
        else ++it;
    }
    if (tickets_.size() >= kMaxTickets) return {};

    static constexpr char kHex[] = "0123456789abcdef";
    std::random_device rd;
    std::mt19937_64 rng(rd());
    std::string ticket;
    ticket.reserve(32);
    for (int i = 0; i < 16; ++i) {
        const auto value = rng();
        ticket.push_back(kHex[(value >> 4) & 0x0F]);
        ticket.push_back(kHex[value & 0x0F]);
    }
    tickets_[ticket] = now + (ttl_seconds > 0 ? ttl_seconds : 30.0);
    return ticket;
}

bool WebuiModule::consume_event_ticket(const std::string& ticket) {
    if (ticket.empty()) return false;
    std::lock_guard<std::mutex> lock(ticket_mutex_);
    auto it = tickets_.find(ticket);
    if (it == tickets_.end()) return false;
    const double now = monotonic_now_ ? monotonic_now_() : monotonic_now();
    const bool valid = it->second > now;
    tickets_.erase(it);
    return valid;
}

std::optional<contracts::WebCommand> WebuiModule::drain_command() {
    return commands_->take_pending();
}

void WebuiModule::complete_command(const std::string& id,
                                  const contracts::WebJson& result,
                                  const std::string& error) {
    commands_->complete(id, result, error);
    contracts::WebJson event;
    event["id"] = id;
    event["status"] = error.empty() ? "completed" : "failed";
    if (!error.empty()) event["error"] = error;
    publish_event("cmd_result", event);
}

contracts::WebCommandResult WebuiModule::command_result(
    const std::string& id) const {
    return commands_->result_for(id);
}

void WebuiModule::add_api_route(const std::string& method,
                                const std::string& pattern,
                                contracts::WebHttpHandler handler,
                                bool regex) {
    // The terminal static catch-all is not an API route and must not make
    // every unknown API path look like a known method mismatch.
    if (pattern != R"((.*))") {
        api_route_methods_[pattern].push_back(method);
    }
    server_->add_route(method, pattern, std::move(handler), regex);
}

std::optional<std::vector<std::string>>
WebuiModule::allowed_api_methods(const std::string& path) const {
    for (const auto& [pattern, methods] : api_route_methods_) {
        bool matches = false;
        if (pattern.find('(') == std::string::npos) {
            matches = path == pattern;
        } else {
            try {
                matches = std::regex_match(path, std::regex(pattern));
            } catch (const std::regex_error&) {
                matches = false;
            }
        }
        if (matches) {
            std::vector<std::string> result = methods;
            std::sort(result.begin(), result.end());
            result.erase(std::unique(result.begin(), result.end()),
                         result.end());
            return result;
        }
    }
    return std::nullopt;
}

void WebuiModule::register_routes() {
    add_api_route("GET", "/healthz",
                       [this](const contracts::HttpRequest&) { return handle_version(); });
    add_api_route("GET", "/api/health",
                       [this](const contracts::HttpRequest&) { return handle_version(); });
    add_api_route("GET", "/api/version",
                       [this](const contracts::HttpRequest&) { return handle_version(); });
    add_api_route("GET", "/api/status",
                       [this](const contracts::HttpRequest& request) {
                           return handle_status(request);
                       });
    add_api_route("GET", "/api/state",
                       [this](const contracts::HttpRequest& request) {
                           return handle_state(request);
                       });
    add_api_route("GET", "/api/system",
                       [this](const contracts::HttpRequest&) {
                           return json_response(200, read_model_->system_info());
                       });
    add_api_route("GET", "/api/config/public",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_public(request);
                       });
    add_api_route("GET", "/api/webui/flags",
                       [this](const contracts::HttpRequest&) {
                           contracts::WebJson flags;
                           flags["skip_check_menu"] = config_.skip_check_menu;
                           flags["qb_traffic_enabled"] = options_.qb_traffic_enabled;
                           flags["relocate_enabled"] = options_.relocate_enabled;
                           if (!options_.ctx_menu.is_null()) {
                               flags["ctx_menu"] = options_.ctx_menu;
                           } else if (!config_.ctx_menu_json.empty()) {
                               try {
                                   flags["ctx_menu"] =
                                       contracts::WebJson::parse(config_.ctx_menu_json);
                               } catch (...) {
                                   flags["ctx_menu"] = nullptr;
                               }
                           } else {
                               flags["ctx_menu"] = nullptr;
                           }
                           return json_response(200, flags);
                       });
    add_api_route("GET", "/api/config",
                       [this](const contracts::HttpRequest&) {
                           return handle_config_get({});
                       });
    add_api_route("PUT", "/api/config",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_put(request);
                       });
    add_api_route("POST", "/api/config/reload",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_reload(request);
                       });
    add_api_route("GET", "/api/config/schema",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_schema(request);
                       });
    add_api_route("POST", "/api/config/preview",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_preview(request);
                       });
    add_api_route("GET", "/api/log",
                       [this](const contracts::HttpRequest& request) {
                           return handle_log(request);
                       });
    add_api_route("GET", "/api/errlog",
                       [this](const contracts::HttpRequest& request) {
                           return handle_errlog(request);
                       });
    add_api_route("POST", "/api/commands",
                       [this](const contracts::HttpRequest& request) {
                           return handle_commands_post(request);
                       });
    add_api_route("GET", R"(/api/cmd/([^/]+))",
                       [this](const contracts::HttpRequest& request) {
                           return handle_command_result(request);
                       },
                       true);
    add_api_route("POST", "/api/events/ticket",
                       [this](const contracts::HttpRequest&) {
                           const std::string ticket = issue_event_ticket();
                           if (ticket.empty()) {
                               return json_response(
                                   503,
                                   error_body("event ticket quota exhausted, retry later",
                                              "event_ticket_quota"));
                           }
                           contracts::WebJson body;
                           body["ticket"] = ticket;
                           body["ttl"] = options_.event_ticket_ttl_seconds;
                           return json_response(200, body);
                       });

    api_route_methods_["/api/events"].push_back("GET");
    server_->add_sse_route(
        "/api/events",
        [this](const contracts::HttpRequest& request) -> std::optional<contracts::HttpResponse> {
            // Ticket consumption is performed before the stream starts. The
            // ordinary bearer/local path is handled by authorize().
            if (request.query.count("ticket")) {
                const std::string ticket = request.query.at("ticket");
                if (consume_event_ticket(ticket)) return std::nullopt;
                // An invalid ticket must not mask a valid bearer/local
                // credential; authorize() performs the normal fallback.
            }
            return authorize(request);
        },
        [this](const contracts::HttpRequest&, contracts::WebSseConnection& stream) {
            if (!stream.write_event("hello", R"({"ok":true})")) return;
            const std::uint64_t subscription = events_.subscribe();
            const auto started = std::chrono::steady_clock::now();
            try {
                while (!stream.closing()) {
                    if (options_.max_stream_lifetime_seconds > 0.0) {
                        const double elapsed =
                            std::chrono::duration<double>(
                                std::chrono::steady_clock::now() - started)
                                .count();
                        if (elapsed >= options_.max_stream_lifetime_seconds) break;
                    }

                    auto event = events_.wait_for(
                        subscription, options_.event_keepalive_seconds);
                    if (!event.has_value()) {
                        if (!stream.write_comment("keepalive")) break;
                        continue;
                    }

                    const std::string type = event->value("type", "message");
                    const contracts::WebJson payload =
                        event->value("payload", contracts::WebJson::object());
                    if (!stream.write_event(type, json_dump(payload))) break;
                }
            } catch (...) {
                // A disconnected client is the normal termination path.
            }
            events_.unsubscribe(subscription);
        });

    // The static mount is the final catch-all.  API paths that have no exact
    // route still receive JSON 404 from handle_static(); non-API unknown paths
    // use the UI's SPA index when a frontend is installed.
    add_api_route("GET", R"((.*))",
                       [this](const contracts::HttpRequest& request) {
                           return handle_static(request);
                       },
                       true);
    add_api_route("HEAD", R"((.*))",
                       [this](const contracts::HttpRequest& request) {
                           return handle_static(request);
                       },
                       true);

    // Unknown /api write methods must also receive the JSON 404 contract.
    // Exact write routes above are registered first and therefore win.
    for (const char* method : {"POST", "PUT", "DELETE", "PATCH"}) {
        add_api_route(
            method, R"((.*))",
            [this](const contracts::HttpRequest& request) {
                return handle_static(request);
            },
            true);
    }
}

namespace {

std::int64_t state_revision_from_snapshot(const contracts::WebJson& snapshot) {
    if (snapshot.contains("rid") && snapshot.at("rid").is_number_integer()) {
        return snapshot.at("rid").get<std::int64_t>();
    }
    if (snapshot.contains("status") &&
        snapshot.at("status").is_object() &&
        snapshot.at("status").contains("rid") &&
        snapshot.at("status").at("rid").is_number_integer()) {
        return snapshot.at("status").at("rid").get<std::int64_t>();
    }
    if (snapshot.contains("status") &&
        snapshot.at("status").is_object() &&
        snapshot.at("status").contains("search_rev") &&
        snapshot.at("status").at("search_rev").is_number_integer()) {
        return snapshot.at("status").at("search_rev").get<std::int64_t>();
    }
    if (snapshot.contains("state_version") &&
        snapshot.at("state_version").is_number_integer()) {
        return snapshot.at("state_version").get<std::int64_t>();
    }
    return 0;
}

std::string request_header_ci(const contracts::HttpRequest& request,
                              const std::string& name) {
    const std::string lower_name = lower_ascii(name);
    for (const auto& [key, value] : request.headers) {
        if (lower_ascii(key) == lower_name) return value;
    }
    return {};
}

bool etag_matches(const std::string& if_none_match,
                  const std::string& etag) {
    if (if_none_match.empty()) return false;
    std::size_t start = 0;
    while (start <= if_none_match.size()) {
        const std::size_t comma = if_none_match.find(',', start);
        std::string token = if_none_match.substr(
            start, comma == std::string::npos ? std::string::npos
                                              : comma - start);
        const auto first = token.find_first_not_of(" \t");
        const auto last = token.find_last_not_of(" \t");
        if (first != std::string::npos) {
            token = token.substr(first, last - first + 1);
        }
        if (token == "*" || token == etag) return true;
        if (token.size() >= 2 && token[0] == 'W' && token[1] == '/') {
            const std::string weak = token.substr(2);
            if (weak == etag) return true;
        }
        if (comma == std::string::npos) break;
        start = comma + 1;
    }
    return false;
}

}  // namespace

contracts::HttpResponse WebuiModule::handle_status(
    const contracts::HttpRequest&) {
    contracts::WebJson snapshot = read_model_->state_snapshot();
    if (!snapshot.is_object()) snapshot = contracts::WebJson::object();
    return json_response(
        200, build_state_status(snapshot, version_));
}

contracts::HttpResponse WebuiModule::handle_state(
    const contracts::HttpRequest& request) {
    const StateQuery query = parse_state_query(request.query);
    if (!query.valid) {
        contracts::WebJson error =
            error_body(query.error_message, query.error_code);
        error["detail"] = contracts::WebJson::array({
            {{"loc", contracts::WebJson::array({"query", query.error_code})},
             {"msg", query.error_message},
             {"type", query.error_code}}});
        return json_response(query.http_status, error);
    }

    const std::string accept_encoding =
        request_header_ci(request, "Accept-Encoding");
    const bool wants_gzip = accepts_gzip(accept_encoding);
    const std::string if_none_match =
        request_header_ci(request, "If-None-Match");

    StateCacheKey cache_key;
    cache_key.view = query.view;
    cache_key.rid = query.rid;
    std::string raw_body;
    std::string gzip_body;
    std::string etag;
    int status_code = 200;

    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        cache_key.revision = read_model_->state_revision();
        auto cached = state_cache_.find(cache_key);
        if (cached != state_cache_.end()) {
            etag = cached->second.etag;
            if (etag_matches(if_none_match, etag)) {
                status_code = 304;
            } else {
                raw_body = cached->second.raw;
                gzip_body = cached->second.gzip;
            }
        } else {
            contracts::WebJson snapshot = read_model_->state_snapshot();
            if (!snapshot.is_object()) {
                snapshot = contracts::WebJson::object();
            }

            const std::int64_t actual_revision =
                state_revision_from_snapshot(snapshot);
            if (actual_revision != cache_key.revision) {
                cache_key.revision = actual_revision;
            }
            if (cached_state_revision_ != cache_key.revision) {
                state_cache_.clear();
                state_lru_.clear();
                cached_state_revision_ = cache_key.revision;
            }

            const contracts::WebJson group_state = state_tracker_->apply(
                cache_key.revision, snapshot, query.view, query.rid);
            contracts::WebJson status =
                build_state_status(snapshot, version_);

            contracts::WebJson response = snapshot;
            response["status"] = std::move(status);
            for (const char* domain_key :
                 {"groups", "torrents", "singles", "shows"}) {
                response.erase(domain_key);
            }
            for (auto it = group_state.begin(); it != group_state.end(); ++it) {
                response[it.key()] = it.value();
            }
            redact_state_secrets(response);

            raw_body = json_dump(response);
            etag = "W/\"" + fnv1a_64_hex(raw_body) + "\"";
            if (raw_body.size() >= 1024) {
                gzip_body = gzip_store(raw_body);
            }

            StateCacheEntry entry;
            entry.raw = raw_body;
            entry.gzip = gzip_body;
            entry.etag = etag;
            state_cache_[cache_key] = std::move(entry);
            state_lru_.push_front(cache_key);
            while (state_lru_.size() > kStateCacheMaxEntries) {
                const StateCacheKey oldest = state_lru_.back();
                state_lru_.pop_back();
                state_cache_.erase(oldest);
            }
        }
    }

    if (status_code == 304) {
        contracts::HttpResponse response;
        response.status = 304;
        response.body.clear();
        response.content_type = "";
        response.headers["ETag"] = etag;
        response.headers["Vary"] = "Accept-Encoding";
        if (wants_gzip && !gzip_body.empty()) {
            response.headers["Content-Encoding"] = "gzip";
        }
        return response;
    }

    contracts::HttpResponse response;
    response.status = 200;
    response.content_type = "application/json; charset=utf-8";
    response.body = (wants_gzip && !gzip_body.empty()) ? gzip_body : raw_body;
    response.headers["ETag"] = etag;
    response.headers["Vary"] = "Accept-Encoding";
    if (wants_gzip && !gzip_body.empty()) {
        response.headers["Content-Encoding"] = "gzip";
        response.headers["Content-Length"] =
            std::to_string(gzip_body.size());
    }
    return response;
}

contracts::HttpResponse WebuiModule::handle_config_public(
    const contracts::HttpRequest& request) {
    if (!is_loopback(request.remote_address)) {
        return json_response(403, error_body("loopback only", "loopback_only"));
    }
    contracts::WebJson body;
    body["web"]["skip_local_verify"] = config_.skip_local_verify;
    return json_response(200, body);
}

namespace {

void mask_sensitive_config(contracts::WebJson& value) {
    static const std::set<std::string> kSensitiveKeys = {
        "password", "passwd", "passkey", "secret", "token", "api_key"};
    if (value.is_object()) {
        for (auto it = value.begin(); it != value.end(); ++it) {
            if (kSensitiveKeys.count(it.key()) && !it.value().is_null()) {
                it.value() = "********";
            } else {
                mask_sensitive_config(it.value());
            }
        }
    } else if (value.is_array()) {
        for (auto& item : value) mask_sensitive_config(item);
    }
}

}  // namespace

contracts::HttpResponse WebuiModule::handle_config_get(
    const contracts::HttpRequest&) {
    contracts::WebJson tree = read_model_->config_tree();
    if (!tree.is_object()) tree = contracts::WebJson::object();

    if ((tree.contains("error") && tree.at("error").is_string()) ||
        (tree.contains("read_error") && tree.at("read_error").is_string())) {
        const std::string message =
            tree.contains("error") && tree.at("error").is_string()
                ? tree.at("error").get<std::string>()
                : tree.at("read_error").get<std::string>();
        return json_response(500, error_body(message, "config_read_failed"));
    }

    mask_sensitive_config(tree);

    contracts::WebJson response;
    response["tree"] = tree;
    response["path"] = "";
    response["masked"] = true;
    response["mask_sentinel"] = "********";
    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_config_put(
    const contracts::HttpRequest& request) {
    contracts::WebJson body;
    try {
        body = contracts::WebJson::parse(request.body);
    } catch (const std::exception&) {
        return json_response(400, error_body("请求体必须是合法 JSON 对象", "invalid_json"));
    }
    if (!body.is_object() || !body.contains("tree") || !body.at("tree").is_object()) {
        return json_response(400, error_body("tree 必须是对象", "invalid_config_tree"));
    }

    const std::string command_id = commands_->submit(
        "save_config", body, monotonic_now());
    contracts::WebJson response;
    response["applied"] = false;
    response["queued"] = true;
    response["command_id"] = command_id;
    response["status"] = "queued";
    response["accepted"] = true;
    response["applied"] = false;
    response["persisted"] = nullptr;
    response["reloaded"] = nullptr;
    response["changes"] = contracts::WebJson::array();
    response["restart_required"] = contracts::WebJson::array();
    return json_response(202, response);
}

contracts::HttpResponse WebuiModule::handle_config_reload(
    const contracts::HttpRequest& request) {
    contracts::WebJson body;
    if (!request.body.empty()) {
        try {
            body = contracts::WebJson::parse(request.body);
        } catch (const std::exception&) {
            return json_response(
                400,
                error_body("请求体必须是合法 JSON 对象", "invalid_json"));
        }
        if (!body.is_object()) {
            return json_response(
                400,
                error_body("请求体必须是 JSON 对象", "invalid_config_tree"));
        }
    } else {
        body = contracts::WebJson::object();
    }

    const std::string command_id = commands_->submit(
        "reload_config", body, monotonic_now());
    contracts::WebJson response;
    response["command_id"] = command_id;
    response["status"] = "queued";
    response["accepted"] = true;
    response["applied"] = false;
    response["persisted"] = nullptr;
    response["reloaded"] = nullptr;
    response["changes"] = contracts::WebJson::array();
    response["restart_required"] = contracts::WebJson::array();
    return json_response(202, response);
}

contracts::WebJson WebuiModule::build_config_schema() const {
    contracts::WebJson tree = read_model_->config_tree();
    if (!tree.is_object()) tree = contracts::WebJson::object();
    contracts::WebJson config =
        tree.contains("config") && tree.at("config").is_object()
            ? tree.at("config")
            : tree;

    static const std::set<std::string> kSensitiveParts = {
        "password", "passwd", "passkey", "secret", "token", "api_key"};
    static const std::set<std::string> kReadonlyPaths = {
        "data_dir", "state_file", "schema_version", "fs", "fs.path_map"};
    static const std::vector<std::string> kLogLevels = {
        "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"};
    static const std::vector<std::string> kNotifyLevels = {
        "INFO", "WARNING", "ERROR"};
    // The remaining notification channels are not implemented by the
    // runtime/parser yet.  Keep this enum aligned with NOTIFY_CHANNELS.
    static const std::vector<std::string> kNotifyChannels = {"platform"};

    contracts::WebJson defaults = contracts::WebJson::object();
    contracts::WebJson default_values = contracts::WebJson::object();
    defaults["web"] = {
        {"enabled", false},
        {"host", "127.0.0.1"},
        {"port", 8080},
        {"token", ""},
        {"skip_local_verify", false},
        {"skip_check_menu", false},
        {"ctx_menu_json", ""},
    };
    defaults["notify"] = {
        {"enabled", false},
        {"min_level", "ERROR"},
        {"quiet_hours", ""},
    };
    std::function<void(const contracts::WebJson&, const std::string&)>
        flatten_defaults = [&](const contracts::WebJson& value,
                              const std::string& prefix) {
            if (!value.is_object()) {
                default_values[prefix] = value;
                return;
            }
            for (auto it = value.begin(); it != value.end(); ++it) {
                const std::string path =
                    prefix.empty() ? it.key() : prefix + "." + it.key();
                flatten_defaults(it.value(), path);
            }
        };
    flatten_defaults(defaults, "");

    auto type_name = [](const contracts::WebJson& value) -> std::string {
        if (value.is_null()) return "null";
        if (value.is_boolean()) return "boolean";
        if (value.is_number_integer()) return "integer";
        if (value.is_number_float()) return "number";
        if (value.is_string()) return "string";
        if (value.is_array()) return "array";
        if (value.is_object()) return "object";
        return "unknown";
    };

    std::function<contracts::WebJson(const std::string&,
                                     const std::string&,
                                     const contracts::WebJson&)>
        build_field = [&](const std::string& key,
                          const std::string& path,
                          const contracts::WebJson& value) {
            contracts::WebJson field;
            field["key"] = key;
            field["path"] = path;
            field["type"] = type_name(value);

            bool sensitive = false;
            for (const std::string& part : kSensitiveParts) {
                if (key == part || path.find(part) != std::string::npos) {
                    sensitive = true;
                    break;
                }
            }
            if (sensitive) {
                field["sensitive"] = true;
                field["default"] = "";
            } else if (default_values.contains(path)) {
                field["default"] = default_values.at(path);
            } else if (value.is_object()) {
                field["default"] = contracts::WebJson::object();
            } else if (value.is_array()) {
                field["default"] = contracts::WebJson::array();
            } else if (value.is_boolean()) {
                field["default"] = false;
            } else if (value.is_number_integer()) {
                field["default"] = 0;
            } else if (value.is_number_float()) {
                field["default"] = 0.0;
            } else if (value.is_string()) {
                field["default"] = "";
            } else {
                field["default"] = nullptr;
            }

            if (kReadonlyPaths.count(path)) field["readonly"] = true;

            if (path == "logging.level") {
                field["enum"] = contracts::WebJson::array();
                for (const auto& level : kLogLevels) {
                    field["enum"].push_back(level);
                }
            } else if (path == "notify.min_level") {
                field["enum"] = contracts::WebJson::array();
                for (const auto& level : kNotifyLevels) {
                    field["enum"].push_back(level);
                }
            }
            if (key == "type" && path.find("channels") != std::string::npos) {
                field["enum"] = contracts::WebJson::array();
                for (const auto& channel : kNotifyChannels) {
                    field["enum"].push_back(channel);
                }
            }

            if (value.is_object()) {
                field["fields"] = contracts::WebJson::array();
                for (auto it = value.begin(); it != value.end(); ++it) {
                    const std::string child_path =
                        path.empty() ? it.key() : path + "." + it.key();
                    field["fields"].push_back(
                        build_field(it.key(), child_path, it.value()));
                }
            } else if (value.is_array()) {
                if (!value.empty()) {
                    field["items_type"] = type_name(value.front());
                    if (value.front().is_object()) {
                        field["fields"] = contracts::WebJson::array();
                        for (auto it = value.front().begin();
                             it != value.front().end(); ++it) {
                            field["fields"].push_back(
                                build_field(it.key(),
                                             path + "[]." + it.key(),
                                             it.value()));
                        }
                    }
                } else {
                    field["items_type"] = "unknown";
                }
            }
            return field;
        };

    contracts::WebJson groups = contracts::WebJson::array();
    contracts::WebJson flat_fields = contracts::WebJson::array();

    // build_field() recursively emits nested fields for each object.  The
    // flat list is a second read-only walk so array item schemas are covered
    // without mutating the grouped tree twice.
    auto append_flat_field = [&](const contracts::WebJson& value,
                                 const std::string& key,
                                 const std::string& path) {
        const contracts::WebJson field = build_field(key, path, value);
        contracts::WebJson flat_field = {
            {"key", key},
            {"path", path},
            {"type", field["type"]},
            {"sensitive", field.value("sensitive", false)},
            {"readonly", field.value("readonly", false)},
        };
        for (const char* optional_key :
             {"enum", "items_type", "default"}) {
            if (field.contains(optional_key)) {
                flat_field[optional_key] = field.at(optional_key);
            }
        }
        flat_fields.push_back(std::move(flat_field));
    };

    std::function<void(const contracts::WebJson&, const std::string&)>
        collect_flat = [&](const contracts::WebJson& value,
                          const std::string& path) {
            if (value.is_object()) {
                for (auto it = value.begin(); it != value.end(); ++it) {
                    const std::string child_path =
                        path.empty() ? it.key() : path + "." + it.key();
                    append_flat_field(it.value(), it.key(), child_path);
                    collect_flat(it.value(), child_path);
                }
            } else if (value.is_array() && !value.empty() &&
                       value.front().is_object()) {
                collect_flat(value.front(), path + "[]");
            }
        };

    for (auto it = config.begin(); it != config.end(); ++it) {
        contracts::WebJson group;
        group["key"] = it.key();
        group["label"] = it.key();
        group["fields"] = contracts::WebJson::array();
        if (it.value().is_object()) {
            for (auto child = it.value().begin();
                 child != it.value().end(); ++child) {
                const std::string child_path =
                    it.key() + "." + child.key();
                group["fields"].push_back(
                    build_field(child.key(), child_path, child.value()));
            }
        } else {
            group["fields"].push_back(
                build_field(it.key(), it.key(), it.value()));
        }
        groups.push_back(std::move(group));
        if (!it.value().is_object()) {
            append_flat_field(it.value(), it.key(), it.key());
        }
        collect_flat(it.value(), it.key());
    }

    contracts::WebJson payload;
    payload["schema_version"] = 1;
    payload["groups"] = std::move(groups);
    payload["fields"] = std::move(flat_fields);
    contracts::WebJson log_levels_json = contracts::WebJson::array();
    for (const auto& level : kLogLevels) log_levels_json.push_back(level);
    contracts::WebJson notify_levels_json = contracts::WebJson::array();
    for (const auto& level : kNotifyLevels) {
        notify_levels_json.push_back(level);
    }
    contracts::WebJson notify_channels_json = contracts::WebJson::array();
    for (const auto& channel : kNotifyChannels) {
        notify_channels_json.push_back(channel);
    }
    payload["constants"] = {
        {"log_levels", std::move(log_levels_json)},
        {"notify_levels", std::move(notify_levels_json)},
        {"notify_channels", std::move(notify_channels_json)},
    };
    payload["levels"] = {
        {"claimed_sections",
         options_.claimed_config_sections.is_object()
             ? options_.claimed_config_sections
             : contracts::WebJson::object()}};
    return payload;
}

contracts::HttpResponse WebuiModule::handle_config_schema(
    const contracts::HttpRequest&) {
    if (options_.config_schema_handler) {
        return options_.config_schema_handler({});
    }
    return json_response(200, build_config_schema());
}

contracts::HttpResponse WebuiModule::handle_config_preview(
    const contracts::HttpRequest& request) {
    if (!options_.config_preview_handler) {
        return json_response(
            501,
            error_body("配置预览尚未接入持久化服务",
                       "config_preview_unavailable"));
    }
    return options_.config_preview_handler(request);
}

contracts::HttpResponse WebuiModule::handle_log(
    const contracts::HttpRequest& request) {
    int lines = 200;
    if (request.query.count("lines")) {
        const auto parsed = parse_integer(request.query.at("lines"));
        if (!parsed) {
            return json_response(400,
                                 error_body("lines 必须是整数",
                                            "invalid_lines"));
        }
        lines = *parsed;
    }
    lines = std::max(10, std::min(lines, 2000));

    if (options_.log_handler) return options_.log_handler(request);

    const std::string level =
        request.query.count("level") ? request.query.at("level") : "";
    contracts::WebJson response;
    response["file"] = options_.log_file_path;
    response["note"] = "";

    if (!options_.log_file_path.empty()) {
        std::error_code error;
        if (std::filesystem::is_regular_file(options_.log_file_path, error)) {
            std::vector<std::string> all =
                read_log_tail(options_.log_file_path);
            auto [filtered, note] =
                filter_log_lines(options_.log_format, all, level);
            if (static_cast<int>(filtered.size()) > lines) {
                filtered.erase(filtered.begin(),
                               filtered.end() - lines);
            }
            response["lines"] = contracts::WebJson::array();
            for (const std::string& line : filtered) {
                response["lines"].push_back(line);
            }
            response["note"] = note;
        } else {
            response["lines"] = contracts::WebJson::array();
        }
    } else {
        response["lines"] = contracts::WebJson::array();
    }
    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_errlog(
    const contracts::HttpRequest& request) {
    if (request.query.count("after")) {
        const auto after = parse_integer(request.query.at("after"));
        if (!after) {
            return json_response(400,
                                 error_body("after 必须是整数",
                                            "invalid_after"));
        }
    }

    if (options_.errlog_handler) return options_.errlog_handler(request);

    contracts::WebJson response;
    response["items"] = contracts::WebJson::array();
    response["last"] = 0;
    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_static(
    const contracts::HttpRequest& request) {
    if (request.path.rfind("/api/", 0) == 0 || request.path == "/api") {
        return json_response(404, error_body("接口不存在", "not_found"));
    }

    if (request.method != "GET" && request.method != "HEAD") {
        return json_response(405, error_body("静态资源仅支持 GET/HEAD",
                                           "method_not_allowed"));
    }

    const std::string decoded_path = percent_decode(request.path);
    if (decoded_path.find('\0') != std::string::npos ||
        decoded_path.find('\\') != std::string::npos) {
        return json_response(400, error_body("非法静态路径", "invalid_path"));
    }

    const std::string cookie_header =
        request.headers.count("cookie") ? request.headers.at("cookie") : "";
    auto cookie_value = [&](const std::string& name) -> std::string {
        std::size_t pos = 0;
        while (pos < cookie_header.size()) {
            const std::size_t semi = cookie_header.find(';', pos);
            std::string item = cookie_header.substr(
                pos, semi == std::string::npos ? std::string::npos
                                               : semi - pos);
            const std::size_t eq = item.find('=');
            if (eq != std::string::npos) {
                std::string key = item.substr(0, eq);
                while (!key.empty() && key.front() == ' ') key.erase(0, 1);
                if (key == name) {
                    std::string value = item.substr(eq + 1);
                    while (!value.empty() && value.back() == ' ')
                        value.pop_back();
                    return value;
                }
            }
            if (semi == std::string::npos) break;
            pos = semi + 1;
        }
        return {};
    };

    const std::string ui = cookie_value("autoqb_ui");
    const bool valid_ui =
        !ui.empty() && ui.size() <= 32 &&
        std::isalpha(static_cast<unsigned char>(ui.front())) &&
        std::all_of(ui.begin(), ui.end(), [](unsigned char ch) {
            return std::isalnum(ch) || ch == '_' || ch == '-';
        });

    std::error_code ec;
    const fs::path base =
        options_.static_dir.empty() ? fs::path()
                                    : fs::weakly_canonical(
                                          options_.static_dir, ec);
    if (ec || options_.static_dir.empty() ||
        !fs::is_directory(base, ec)) {
        contracts::HttpResponse response;
        response.status = 404;
        response.content_type = "text/plain; charset=utf-8";
        response.body = "frontend unavailable";
        return response;
    }
    if (static_version_.empty()) {
        static_version_ = compute_static_fingerprint(base);
    }

    auto redirect = [](const std::string& location) {
        contracts::HttpResponse response;
        response.status = 307;
        response.headers["Location"] = location;
        response.content_type = "text/plain; charset=utf-8";
        response.body = "";
        return response;
    };

    if ((request.method == "GET" || request.method == "HEAD") &&
        request.path == "/") {
        if (valid_ui) {
            const fs::path remembered = base / ui / "index.html";
            if (fs::is_regular_file(remembered, ec)) {
                return redirect("/" + ui + "/");
            }
        }
        const fs::path default_ui = base / "atlas" / "index.html";
        if (fs::is_regular_file(default_ui, ec)) return redirect("/atlas/");
    }

    if ((request.method == "GET" || request.method == "HEAD") &&
        (request.path == "/newui" || request.path.rfind("/newui/", 0) == 0)) {
        const std::string suffix =
            request.path.size() > 6 ? request.path.substr(6) : "/";
        return redirect("/prism" + (suffix == "/" ? "/" : suffix));
    }

    std::vector<std::string> segments;
    std::size_t start = 0;
    while (start < decoded_path.size()) {
        const std::size_t slash = decoded_path.find('/', start);
        std::string segment = decoded_path.substr(
            start, slash == std::string::npos ? std::string::npos
                                              : slash - start);
        if (!segment.empty()) {
            if (segment == "." || segment == ".." ||
                segment.front() == '.') {
                contracts::HttpResponse response;
                response.status = 403;
                response.content_type = "text/plain; charset=utf-8";
                response.body = "forbidden";
                return response;
            }
            segments.push_back(segment);
        }
        if (slash == std::string::npos) break;
        start = slash + 1;
    }

    fs::path target = base;
    for (const std::string& segment : segments) target /= segment;
    const fs::path canonical_target = fs::weakly_canonical(target, ec);
    if (ec) {
        contracts::HttpResponse response;
        response.status = 404;
        response.content_type = "text/plain; charset=utf-8";
        response.body = "not found";
        return response;
    }

    const fs::path relative = fs::relative(canonical_target, base, ec);
    if (ec || relative.empty() || relative.begin()->string() == "..") {
        contracts::HttpResponse response;
        response.status = 403;
        response.content_type = "text/plain; charset=utf-8";
        response.body = "forbidden";
        return response;
    }

    fs::path file = canonical_target;
    if (fs::is_directory(file, ec)) file /= "index.html";

    if (!fs::is_regular_file(file, ec)) {
        // SPA fallback: try an index.html in the nearest existing ancestor
        // directory (e.g. /atlas/client-side-route -> /atlas/index.html).
        fs::path cursor = canonical_target;
        fs::path fallback;
        while (true) {
            const fs::path candidate = cursor / "index.html";
            if (fs::is_regular_file(candidate, ec)) {
                fallback = candidate;
                break;
            }
            if (cursor == base || cursor.parent_path() == cursor) break;
            cursor = cursor.parent_path();
        }
        if (!fallback.empty()) file = fallback;
    }

    if (!fs::is_regular_file(file, ec)) {
        contracts::HttpResponse response;
        response.status = 404;
        response.content_type = "text/plain; charset=utf-8";
        response.body = "not found";
        response.headers["Cache-Control"] = "no-cache";
        return response;
    }

    std::ifstream input(file, std::ios::binary);
    if (!input) {
        contracts::HttpResponse response;
        response.status = 500;
        response.content_type = "text/plain; charset=utf-8";
        response.body = "read failed";
        return response;
    }
    std::string body((std::istreambuf_iterator<char>(input)),
                     std::istreambuf_iterator<char>());
    const std::string content_type = content_type_for(file.string());
    const bool is_html =
        content_type.find("text/html") != std::string::npos;
    if (is_html && !static_version_.empty()) {
        std::size_t marker = body.find("__AQB_V__");
        while (marker != std::string::npos) {
            body.replace(marker, std::string("__AQB_V__").size(),
                        static_version_);
            marker = body.find("__AQB_V__", marker + static_version_.size());
        }
    }

    const auto mtime = fs::last_write_time(file, ec);
    const std::size_t size = body.size();
    const std::string etag =
        "\"" + std::to_string(size) + "-" +
        std::to_string(mtime.time_since_epoch().count()) + "\"";

    const std::string if_none_match =
        request.headers.count("if-none-match")
            ? request.headers.at("if-none-match")
            : "";
    if (etag_matches(if_none_match, etag)) {
        contracts::HttpResponse response;
        response.status = 304;
        response.content_type = content_type;
        response.headers["ETag"] = etag;
        response.headers["Cache-Control"] = "no-cache";
        response.headers["Last-Modified"] = http_last_modified(mtime);
        return response;
    }

    const std::string version_query =
        request.query.count("v") ? request.query.at("v") : "";
    const bool matching_static_version =
        !static_version_.empty() && version_query == static_version_;

    contracts::HttpResponse response;
    response.status = 200;
    response.content_type = content_type;
    response.body = request.method == "HEAD" ? std::string() : std::move(body);
    response.headers["ETag"] = etag;
    response.headers["Last-Modified"] = http_last_modified(mtime);
    response.headers["Content-Length"] = std::to_string(size);
    response.headers["X-Content-Type-Options"] = "nosniff";
    response.headers["Cache-Control"] =
        (!is_html && matching_static_version)
            ? "public, max-age=31536000, immutable"
            : "no-cache";
    return response;
}

contracts::HttpResponse WebuiModule::handle_commands_post(
    const contracts::HttpRequest& request) {
    contracts::WebJson body;
    try {
        body = contracts::WebJson::parse(request.body);
    } catch (const std::exception&) {
        return json_response(400, error_body("请求体必须是合法 JSON 对象", "invalid_json"));
    }
    if (!body.is_object() || !body.contains("type") ||
        !body.at("type").is_string() || body.at("type").get<std::string>().empty()) {
        return json_response(400, error_body("type 必须是非空字符串", "invalid_command_type"));
    }

    const std::string type = body.at("type").get<std::string>();
    contracts::WebJson payload =
        body.contains("payload") ? body.at("payload") : contracts::WebJson::object();
    const std::string id = commands_->submit(type, payload, monotonic_now());

    contracts::WebJson response;
    response["id"] = id;
    response["command_id"] = id;
    response["status"] = "queued";
    return json_response(202, response);
}

contracts::HttpResponse WebuiModule::handle_command_result(
    const contracts::HttpRequest& request) {
    if (request.path_params.empty()) {
        return json_response(400, error_body("缺少命令 ID", "missing_command_id"));
    }
    const auto result = commands_->result_for(request.path_params.front());
    contracts::WebJson body;
    body["id"] = result.id;
    body["status"] = result.status;
    if (!result.result.is_null()) body["result"] = result.result;
    if (!result.error.empty()) body["error"] = result.error;

    int http_status = 200;
    if (result.status == "failed") {
        http_status = result.result.value("http_status", 500);
        if (!result.result.contains("error_code") &&
            !result.error.empty()) {
            body["error_code"] = "command_failed";
        }
    }
    return json_response(http_status, body);
}

contracts::HttpResponse WebuiModule::handle_system(
    const contracts::HttpRequest&) {
    return json_response(200, read_model_->system_info());
}

contracts::HttpResponse WebuiModule::handle_version() const {
    contracts::WebJson body;
    body["version"] = version_;
    body["schema_version"] = 1;
    return json_response(200, body);
}

std::optional<contracts::HttpResponse> WebuiModule::authorize(
    const contracts::HttpRequest& request) {
    const bool presented_credentials =
        request.headers.count("authorization") || request.query.count("ticket");

    // Host/Origin CSRF protection runs before the non-API static bypass,
    // matching the Python global dependency.
    if (config_.skip_local_verify && !presented_credentials) {
        const std::string host_header =
            request.headers.count("host") ? request.headers.at("host") : "";
        if (!host_allowed(host_header)) {
            return json_response(403,
                                 error_body("host not allowed (cross-site protection)",
                                            "host_not_allowed"));
        }
        if ((request.method == "POST" || request.method == "PUT" ||
             request.method == "DELETE" || request.method == "PATCH") &&
            request.headers.count("origin")) {
            const std::string origin = request.headers.at("origin");
            if (!host_allowed(origin) ||
                !origin_host_matches(origin, host_header)) {
                return json_response(403,
                                     error_body("origin not allowed (cross-site protection)",
                                                "origin_not_allowed"));
            }
        }
    }

    const bool is_api = request.path.rfind("/api/", 0) == 0 || request.path == "/api";
    if (!is_api) return std::nullopt;

    if (request.method != "HEAD") {
        const auto allowed = allowed_api_methods(request.path);
        if (allowed) {
            const bool method_allowed =
                std::find(allowed->begin(), allowed->end(),
                          request.method) != allowed->end();
            if (!method_allowed) {
                std::string allow_header;
                for (std::size_t i = 0; i < allowed->size(); ++i) {
                    if (i) allow_header += ", ";
                    allow_header += (*allowed)[i];
                }
                contracts::HttpResponse response = json_response(
                    405, error_body("method not allowed",
                                    "method_not_allowed"));
                response.headers["Allow"] = allow_header;
                return response;
            }
        }
    }

    // Liveness/version probes are intentionally unauthenticated so process
    // supervisors and read-only browser bootstraps can inspect readiness.
    if (request.path == "/healthz" || request.path == "/api/health" ||
        request.path == "/api/version") {
        return std::nullopt;
    }

    if (request.path == "/api/config/public") {
        if (!is_loopback(request.remote_address)) {
            return json_response(403, error_body("loopback only", "loopback_only"));
        }
        return std::nullopt;
    }

    if (config_.skip_local_verify && is_loopback(request.remote_address)) {
        return std::nullopt;
    }

    const auto auth_it = request.headers.find("authorization");
    if (auth_it == request.headers.end() ||
        auth_it->second.rfind("Bearer ", 0) != 0) {
        return json_response(401, error_body("invalid token", "invalid_token"));
    }
    std::string token = auth_it->second.substr(7);
    while (!token.empty() && (token.front() == ' ' || token.front() == '\t')) {
        token.erase(token.begin());
    }
    while (!token.empty() && (token.back() == ' ' || token.back() == '\t')) {
        token.pop_back();
    }
    if (token.empty() || config_.token.empty() ||
        !constant_time_equal(token, config_.token)) {
        return json_response(401, error_body("invalid token", "invalid_token"));
    }
    return std::nullopt;
}

bool WebuiModule::is_loopback(const std::string& address) const {
    if (address == "::1" || address == "::ffff:127.0.0.1") return true;
    return address.rfind("127.", 0) == 0;
}

bool WebuiModule::host_allowed(const std::string& host_header) const {
    if (host_header.empty()) return false;
    const std::string hostname = host_part(host_header);

    static const std::vector<std::string> kLoopbackNames = {
        "localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1"};
    for (const auto& allowed : kLoopbackNames) {
        if (hostname == allowed) return true;
    }
    if (!config_.host.empty()) {
        const std::string configured = lower_ascii(host_part(config_.host));
        if (hostname == configured) return true;
    }
    return hostname.size() > 10 &&
           hostname.compare(hostname.size() - 10, 10, ".localhost") == 0;
}

bool WebuiModule::constant_time_equal(const std::string& a,
                                      const std::string& b) {
    if (a.size() != b.size()) return false;
    unsigned char diff = 0;
    for (std::size_t i = 0; i < a.size(); ++i) {
        diff |= static_cast<unsigned char>(a[i] ^ b[i]);
    }
    return diff == 0;
}

std::string WebuiModule::json_dump(const contracts::WebJson& json) {
    return json.dump(-1, ' ', false);
}

contracts::HttpResponse WebuiModule::json_response(
    int status, const contracts::WebJson& body) {
    contracts::HttpResponse response;
    response.status = status;
    response.content_type = "application/json; charset=utf-8";
    response.body = json_dump(body);
    return response;
}

contracts::WebJson WebuiModule::error_body(const std::string& error,
                                           const std::string& code) {
    contracts::WebJson body;
    body["ok"] = false;
    body["error"] = error;
    body["detail"] = error;
    body["code"] = code;
    return body;
}

}  // namespace auto_qb::webui
