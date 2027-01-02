#include "auto_qb/webui/module.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cctype>
#include <cstdint>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <map>
#include <random>
#include <regex>
#include <set>
#include <sstream>
#include <utility>

#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/version.hpp"
#include "url_credential_redaction.hpp"

namespace auto_qb::webui {
namespace fs = std::filesystem;
namespace {

using url_credentials::lower_ascii;
using url_credentials::mask_search_url;
using url_credentials::search_url_needs_masking;
using url_credentials::tracker_like_key;

double monotonic_now() {
    return std::chrono::duration<double>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

void mask_search_credentials(contracts::WebJson& value,
                            const std::string& key = "") {
    if (value.is_object()) {
        for (auto& [child_key, child] : value.items()) {
            mask_search_credentials(child, child_key);
        }
        return;
    }
    if (value.is_array()) {
        for (contracts::WebJson& child : value) {
            mask_search_credentials(child, key);
        }
        return;
    }
    if (!value.is_string()) return;

    const bool tracker_field = tracker_like_key(key);
    const std::string raw = value.get<std::string>();
    if (search_url_needs_masking(raw, tracker_field)) {
        value = mask_search_url(raw, tracker_field);
    }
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
    prune_results_locked();
    pending_order_.push_back(id);
    pending_[id] = std::move(command);
    contracts::WebCommandResult result;
    result.id = id;
    result.status = "queued";
    result.updated_at = now;
    results_[id] = std::move(result);
    cv_.notify_all();
    return id;
}

void CommandQueue::prune_results_locked() {
    // Sustained command traffic must not grow results_ without bound (F18).
    // Terminal receipts are tracked in completion order; evict the oldest
    // first while active queued/in-flight commands are never touched.
    static constexpr std::size_t kMaxResults = 512;
    while (results_.size() >= kMaxResults && !result_order_.empty()) {
        const std::string id = result_order_.front();
        result_order_.pop_front();
        results_.erase(id);
    }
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
        in_flight_.insert(id);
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
    in_flight_.erase(id);
    // A receipt cancelled while still queued must not be overwritten by a late
    // complete(); an in-flight command is never cancelled, so its real result
    // is always written (F17/F22).
    const auto existing = results_.find(id);
    if (existing != results_.end() && existing->second.status == "failed" &&
        existing->second.result.value("error_code", "") == "command_timeout") {
        cv_.notify_all();
        return;
    }
    contracts::WebCommandResult stored;
    stored.id = id;
    stored.result = result;
    stored.error = error;
    stored.status = error.empty() ? "completed" : "failed";
    stored.updated_at = now;
    results_[id] = std::move(stored);
    result_order_.push_back(id);
    cv_.notify_all();
}

bool CommandQueue::cancel(const std::string& id,
                          const std::string& error,
                          const std::string& error_code,
                          int http_status) {
    std::lock_guard<std::mutex> lock(mutex_);
    // Only queued commands can be aborted safely; an in-flight command is
    // already executing on the main loop and must report its real outcome.
    if (in_flight_.count(id) != 0 || pending_.erase(id) == 0) return false;
    pending_order_.erase(
        std::remove(pending_order_.begin(), pending_order_.end(), id),
        pending_order_.end());
    const auto it = results_.find(id);
    if (it == results_.end() || it->second.status != "queued") return false;
    it->second.status = "failed";
    it->second.error = error.empty() ? "command cancelled" : error;
    it->second.result["error_code"] =
        error_code.empty() ? "command_timeout" : error_code;
    it->second.result["http_status"] = http_status > 0 ? http_status : 504;
    it->second.result["ok"] = false;
    result_order_.push_back(id);
    cv_.notify_all();
    return true;
}

bool CommandQueue::wait_for(const std::string& id,
                            std::chrono::steady_clock::time_point deadline,
                            contracts::WebCommandResult& out) const {
    std::unique_lock<std::mutex> lock(mutex_);
    for (;;) {
        const auto it = results_.find(id);
        if (it != results_.end() &&
            (it->second.status == "completed" || it->second.status == "failed")) {
            out = it->second;
            return true;
        }
        if (cv_.wait_until(lock, deadline) == std::cv_status::timeout) {
            out = it != results_.end() ? it->second : contracts::WebCommandResult{};
            if (out.id.empty()) out.id = id;
            if (out.status.empty()) out.status = "pending";
            return false;
        }
    }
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
    full_config_ = config;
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
    clear_state_cache();
    cached_state_revision_ = -1;
    if (state_tracker_) state_tracker_->reset(-1, contracts::WebJson::object());
}

std::size_t WebuiModule::state_cache_bytes_used() {
    std::lock_guard<std::mutex> lock(state_mutex_);
    return state_cache_bytes_;
}

// One LRU node per cached body.  Exposed so tests can pin that a same-key
// replacement never leaves a stale node behind.
std::size_t WebuiModule::state_cache_entries() {
    std::lock_guard<std::mutex> lock(state_mutex_);
    return state_lru_.size();
}

// Capacity rather than size: the cache pays for the allocated buffer.  The
// writer hands over the builder's buffer (at most twice the body) and
// gzip_store reserves exactly what it writes.
std::size_t WebuiModule::state_entry_bytes(const StateCacheEntry& entry) {
    return entry.raw->capacity() +
           (entry.gzip ? entry.gzip->capacity() : 0);
}

void WebuiModule::touch_state_cache(
    std::map<StateCacheKey, StateCacheEntry>::iterator it) {
    state_lru_.splice(state_lru_.begin(), state_lru_, it->second.lru);
}

void WebuiModule::insert_state_cache(const StateCacheKey& key,
                                     StateCacheEntry entry) {
    // Byte budget (plan cpp-acceptance-perf B2): a body larger than the whole
    // budget never enters the cache, so every request for it recomputes; the
    // eviction loop below only shrinks an already-fitting cache under budget
    // pressure, it must not be left to eject every other entry and then keep
    // this oversized entry as the sole survivor.
    // The check runs before touching any existing entry: a candidate that
    // does not fit leaves the previously cached entry of this same key in
    // place (its body is still valid for the current generation) instead of
    // evicting the old cached body along with the rejected candidate.
    if (state_entry_bytes(entry) > options_.state_cache_byte_budget) {
        return;
    }
    const auto existing = state_cache_.find(key);
    if (existing != state_cache_.end()) {
        state_cache_bytes_ -= state_entry_bytes(existing->second);
        state_lru_.erase(existing->second.lru);
        state_cache_.erase(existing);
    }
    state_lru_.push_front(key);
    entry.lru = state_lru_.begin();
    state_cache_bytes_ += state_entry_bytes(entry);
    state_cache_[key] = std::move(entry);
    // Drop least recently used entries until the cache fits.
    while (state_cache_bytes_ > options_.state_cache_byte_budget &&
           !state_lru_.empty()) {
        const auto oldest = state_cache_.find(state_lru_.back());
        state_cache_bytes_ -= state_entry_bytes(oldest->second);
        state_cache_.erase(oldest);
        state_lru_.pop_back();
    }
}

void WebuiModule::clear_state_cache() {
    state_cache_.clear();
    state_lru_.clear();
    state_cache_bytes_ = 0;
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

void WebuiModule::set_extension_handler(JsonHttpRequestHandler handler) {
    options_.extension_handler = std::move(handler);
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
        auto& entry = api_route_methods_[pattern];
        entry.first = regex;
        entry.second.push_back(method);
        if (regex) {
            api_route_regex_cache_[pattern] = std::regex(pattern);
        }
    }
    contracts::WebHttpHandler wrapped =
        [this, handler = std::move(handler)](
            const contracts::HttpRequest& request) mutable {
            try {
                contracts::HttpResponse response = handler(request);
                record_http_failure(request, response);
                return response;
            } catch (const std::exception& error) {
                const std::string safe_detail =
                    contracts::ErrorEventRing::sanitize(
                        std::string("internal server error: ") +
                        error.what());
                contracts::HttpResponse response = json_response(
                    500, error_body(safe_detail, "internal_error"));
                record_http_failure(request, response);
                return response;
            } catch (...) {
                contracts::HttpResponse response = json_response(
                    500,
                    error_body("internal server error", "internal_error"));
                record_http_failure(request, response);
                return response;
            }
        };
    server_->add_route(method, pattern, std::move(wrapped), regex);
}

std::optional<std::vector<std::string>>
WebuiModule::allowed_api_methods(const std::string& path) const {
    // Overlapping exact and parameterised routes are common (e.g. GET
    // /api/torrents/{hash} vs POST /api/torrents/add), so union the methods of
    // every matching pattern rather than stopping at the first one.
    std::vector<std::string> result;
    for (const auto& [pattern, entry] : api_route_methods_) {
        bool matches = false;
        if (!entry.first) {
            matches = path == pattern;
        } else {
            const auto regex_it = api_route_regex_cache_.find(pattern);
            if (regex_it != api_route_regex_cache_.end()) {
                try {
                    matches = std::regex_match(path, regex_it->second);
                } catch (const std::regex_error&) {
                    matches = false;
                }
            }
        }
        if (matches) {
            result.insert(result.end(),
                          entry.second.begin(), entry.second.end());
        }
    }
    if (result.empty()) return std::nullopt;
    std::sort(result.begin(), result.end());
    result.erase(std::unique(result.begin(), result.end()), result.end());
    return result;
}

void WebuiModule::register_routes() {
    using Json = contracts::WebJson;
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
    add_api_route("GET", "/api/groups",
                       [this](const contracts::HttpRequest& request) {
                           return handle_groups(request);
                       });
    add_api_route("GET", "/api/search",
                       [this](const contracts::HttpRequest& request) {
                           return handle_search(request);
                       });
    add_api_route("GET", "/api/stats",
                       [this](const contracts::HttpRequest& request) {
                           return handle_stats(request);
                       });
    add_api_route("GET", "/api/categories",
                       [this](const contracts::HttpRequest& request) {
                           return handle_categories(request);
                       });
    add_api_route("GET", "/api/tags",
                       [this](const contracts::HttpRequest& request) {
                           return handle_tags(request);
                       });
    add_api_route("GET", "/api/speed/mode",
                       [this](const contracts::HttpRequest& request) {
                           return handle_speed_mode(request);
                       });

    // The following Python write endpoints are not backed by a direct C++
    // command adapter yet.  Do not enqueue them or report success: an explicit
    // 501 keeps the HTTP contract honest until command mapping exists.
    for (const auto& [path, command] : std::vector<std::pair<std::string, std::string>>{
             {"/api/categories", "create_category"},
             {"/api/categories/edit", "edit_category"},
             {"/api/categories/remove", "remove_categories"},
             {"/api/tags", "create_tags"},
             {"/api/tags/remove", "delete_tags"},
             {"/api/speed/override", "speed_override"},
             {"/api/speed/alt", "speed_alt_set"},
             {"/api/speed/alt/toggle", "speed_alt_toggle"}}) {
        add_api_route("POST", path,
                      [this, command](const contracts::HttpRequest& request) {
                          return handle_unsupported_write(request, command);
                      });
    }
    for (const auto& [action, command] :
         std::vector<std::pair<std::string, std::string>>{
             {"pause", "pause_group"},
             {"resume", "resume_group"},
             {"reannounce", "reannounce_group"},
             {"delete", "delete_group"}}) {
        const std::string pattern =
            std::string(R"(/api/groups/[^/]+/)") + action;
        add_api_route("POST", pattern,
                      [this, command](const contracts::HttpRequest& request) {
                          return handle_unsupported_write(request, command);
                      },
                      true);
    }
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

    add_api_route("GET", "/api/traffic/monitor/status",
                       [this](const contracts::HttpRequest& request) {
                           return handle_traffic_status(request);
                       });
    add_api_route("GET", "/api/traffic/history",
                       [this](const contracts::HttpRequest& request) {
                           return handle_traffic_history(request);
                       });
    add_api_route("GET", "/api/traffic/qb/global",
                       [this](const contracts::HttpRequest& request) {
                           return handle_traffic_qb(request);
                       });
    add_api_route("GET", R"(/api/traffic/qb/torrent/([^/]+))",
                       [this](const contracts::HttpRequest& request) {
                           return handle_traffic_qb(request);
                       },
                       true);
    add_api_route("GET", R"(/api/traffic/qb/group/([^/]+))",
                       [this](const contracts::HttpRequest& request) {
                           return handle_traffic_qb(request);
                       },
                       true);
    if (options_.traffic_stream_sse_handler) {
        api_route_methods_["/api/traffic/qb/stream"].second.push_back("GET");
        server_->add_sse_route(
            "/api/traffic/qb/stream",
            [this](const contracts::HttpRequest& request)
                -> std::optional<contracts::HttpResponse> {
                if (auto denied = authorize(request); denied) return denied;
                if (options_.traffic_stream_scope_guard)
                    return options_.traffic_stream_scope_guard(request);
                return std::nullopt;
            },
            [this](const contracts::HttpRequest& request,
                   contracts::WebSseConnection& stream) {
                if (options_.traffic_stream_sse_handler)
                    options_.traffic_stream_sse_handler(request, stream);
            });
    } else {
        add_api_route("GET", "/api/traffic/qb/stream",
                       [this](const contracts::HttpRequest& request) {
                           return handle_traffic_stream(request);
                       });
    }

    add_api_route("PUT", "/api/traffic/monitor/config",
                       [this](const contracts::HttpRequest& request) {
                           if (!request.body.empty()) {
                               Json body;
                               try {
                                   body = Json::parse(request.body);
                               } catch (...) {
                                   return json_response(
                                       400,
                                       error_body("请求体必须是合法 JSON 对象",
                                                  "invalid_json"));
                               }
                               if (body.is_null()) body = Json::object();
                               if (!body.is_object()) {
                                   return json_response(
                                       422,
                                       error_body("请求体必须是 JSON 对象",
                                                  "invalid_body"));
                               }
                               if (!body.contains("config") ||
                                   !body.at("config").is_object()) {
                                   return json_response(
                                       400,
                                       error_body(
                                           "config 必须是对象(工具配置全量载荷)",
                                           "invalid_traffic_config"));
                               }
                           }
                           return handle_extension_route(
                               request, "traffic_monitor_config",
                               "global_traffic_monitor 工具控制面未接入 C++ 构建，"
                               "未转发配置写请求");
                       });
    add_api_route("POST", "/api/traffic/monitor/autostart",
                       [this](const contracts::HttpRequest& request) {
                           Json body;
                           try {
                               body = Json::parse(request.body.empty() ? "{}"
                                                                       : request.body);
                           } catch (...) {
                               return json_response(
                                   400, error_body("请求体必须是合法 JSON 对象",
                                                   "invalid_json"));
                           }
                           if (body.is_null()) body = Json::object();
                           if (!body.is_object()) {
                               return json_response(
                                   422,
                                   error_body("请求体必须是 JSON 对象",
                                              "invalid_body"));
                           }
                           std::string action;
                           if (body.contains("action") &&
                               body.at("action").is_string()) {
                               action = body.at("action").get<std::string>();
                               action.erase(action.begin(),
                                            std::find_if_not(action.begin(), action.end(),
                                                [](unsigned char c) { return std::isspace(c); }));
                               action.erase(std::find_if_not(action.rbegin(), action.rend(),
                                                [](unsigned char c) { return std::isspace(c); }).base(),
                                            action.end());
                           }
                           if (action != "install" && action != "uninstall") {
                               return json_response(
                                   400,
                                   error_body("action 必须是 install 或 uninstall",
                                              "invalid_traffic_action"));
                           }
                           return handle_extension_route(
                               request, "traffic_monitor_autostart",
                               "global_traffic_monitor 开机自启控制未接入，未执行写操作");
                       });
    for (const char* path : {
             "/api/traffic/monitor/relaunch",
             "/api/traffic/monitor/shutdown",
             "/api/traffic/monitor/claim"}) {
        add_api_route("POST", path,
                       [this, path](const contracts::HttpRequest& request) {
                           return handle_extension_route(
                               request,
                               std::string("traffic_monitor_") +
                                   (std::string(path).find("relaunch") !=
                                            std::string::npos
                                        ? "relaunch"
                                    : std::string(path).find("shutdown") !=
                                              std::string::npos
                                          ? "shutdown"
                                          : "claim"),
                               "global_traffic_monitor 进程/安装控制未接入，未执行写操作");
                       });
    }
    add_api_route("POST", "/api/traffic/monitor/notify",
                       [this](const contracts::HttpRequest& request) {
                           const auto first = request.body.find_first_not_of(" \t\r\n");
                           if (first == std::string::npos) {
                               return json_response(
                                   400, error_body("事件体必须是 JSON 对象",
                                                   "invalid_traffic_event"));
                           }
                           const auto last = request.body.find_last_not_of(" \t\r\n");
                           if (request.body.compare(first, last - first + 1, "null") == 0) {
                               return json_response(
                                   400, error_body("事件体必须是 JSON 对象",
                                                   "invalid_traffic_event"));
                           }
                           Json event;
                           try {
                               event = Json::parse(request.body);
                           } catch (...) {
                               return json_response(
                                   400, error_body("请求体必须是合法 JSON 对象",
                                                   "invalid_json"));
                           }
                           if (!event.is_object()) {
                               return json_response(
                                   422, error_body("请求体必须是 JSON 对象",
                                                   "invalid_body"));
                           }
                           if (options_.extension_handler) {
                               return options_.extension_handler(request);
                           }
                           std::vector<std::string> errors;
                           const auto nonnegative_int =
                               [&](const char* key, bool require_positive) {
                                   if (!event.contains(key) ||
                                       event.at(key).is_boolean() ||
                                       !event.at(key).is_number_integer()) {
                                       errors.push_back(
                                           std::string(key) + ": 期望整数");
                                       return;
                                   }
                                   const long long value =
                                       event.at(key).get<long long>();
                                   if (value < 0 ||
                                       (require_positive && value == 0)) {
                                       errors.push_back(
                                           std::string(key) + ": 期望" +
                                           (require_positive ? "正数" : "非负整数"));
                                   }
                               };
                           nonnegative_int("event_id", false);
                           if (!event.contains("day") ||
                               !event.at("day").is_string() ||
                               event.at("day").get<std::string>().empty()) {
                               errors.push_back("day: 期望非空字符串");
                           }
                           for (const char* key :
                                {"up_bytes", "down_bytes", "total_bytes"}) {
                               if (!event.contains(key) ||
                                   event.at(key).is_boolean() ||
                                   !event.at(key).is_number()) {
                                   errors.push_back(
                                       std::string(key) + ": 期望非负数字");
                                   continue;
                               }
                               const double value =
                                   event.at(key).get<double>();
                               if (!std::isfinite(value) || value < 0) {
                                   errors.push_back(
                                       std::string(key) + ": 期望非负有限数字");
                               }
                           }
                           if (!event.contains("ts") ||
                               event.at("ts").is_boolean() ||
                               !event.at("ts").is_number() ||
                               !std::isfinite(event.at("ts").get<double>()) ||
                               event.at("ts").get<double>() <= 0) {
                               errors.push_back("ts: 期望正数(epoch 秒)");
                           }
                           if (!errors.empty()) {
                               Json detail = Json::array();
                               for (const auto& message : errors) {
                                   detail.push_back(message);
                               }
                               Json response = error_body(
                                   "流量阈值事件字段非法",
                                   "invalid_traffic_event");
                               response["detail"] = std::move(detail);
                               return json_response(400, response);
                           }
                           return handle_extension_route(
                               request, "refresh_traffic",
                               "流量阈值事件的主循环命令映射未接入；事件未入队，"
                               "也未修改流量快照");
                       });

    add_api_route("GET", "/api/transfer/targets",
                       [this](const contracts::HttpRequest& request) {
                           return handle_transfer_targets(request);
                       });
    add_api_route("GET", "/api/transfer/state",
                       [this](const contracts::HttpRequest& request) {
                           return handle_transfer_state(request);
                       });
    add_api_route("GET", "/api/transfer/batches",
                       [this](const contracts::HttpRequest& request) {
                           return handle_transfer_batches(request);
                       });
    add_api_route("POST", "/api/transfer/run",
                       [this](const contracts::HttpRequest& request) {
                           return handle_transfer_write(request, true);
                       });
    add_api_route("POST", "/api/transfer/test",
                       [this](const contracts::HttpRequest& request) {
                           return handle_transfer_write(request, false);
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

    api_route_methods_["/api/events"].second.push_back("GET");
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

    // Explicit manifest of the remaining Python API routes awaiting C++ domain
    // delegation (webui-parity S1).  Every entry is registered before the
    // static catch-all so api_route_methods_ (405 + Allow) and the auth guard
    // see the full Python route surface.  Requests forward to the injected
    // extension_handler, or return the honest 501 not-implemented contract.
    struct ExtensionRoute {
        const char* method;
        std::string pattern;
        bool regex;
        const char* command;
    };
    std::vector<ExtensionRoute> extension_routes = {
        // groups writes (/api/groups/{key}/pause|resume|reannounce|delete) and
        // torrent_detail writes (categories/tags/speed) are already registered
        // above and forward through handle_unsupported_write().
        {"GET", "/api/backup/export", false, "backup_export"},
        {"POST", "/api/backup/import", false, "backup_import"},
        {"POST", "/api/expr/eval", false, "expr_eval"},
        {"GET", "/api/fs/dirs", false, "fs_dirs"},
        {"POST", "/api/fs/mkdir", false, "fs_mkdir"},
        {"POST", "/api/open-path", false, "open_path"},
        {"GET", "/api/paths", false, "paths_get"},
        {"GET", "/api/keys", false, "keys_get"},
        {"PUT", "/api/keys", false, "keys_put"},
        {"GET", "/api/sites/missing", false, "sites_missing"},
        {"GET", "/api/relocate/chain", false, "relocate_chain"},
        {"POST", "/api/relocate/finalize-now", false, "relocate_finalize_now"},
        {"POST", "/api/relocate/bt_backup_probe", false,
         "relocate_bt_backup_probe"},
        {"POST", "/api/relocate/precheck-add", false, "relocate_precheck_add"},
        {"POST", "/api/relocate/cancel", false, "relocate_cancel"},
        {"POST", "/api/relocate/history/clear", false,
         "relocate_history_clear"},
        {"POST", "/api/hr/confirm-empty", false, "hr_confirm_empty"},
        {"POST", "/api/hr/refresh", false, "hr_refresh"},
        {"GET", "/api/hr/status", false, "hr_status"},
        {"GET", R"(/api/hr/sites/([^/]+)/entries)", true, "hr_site_entries"},
        {"GET", "/api/hr/history", false, "hr_history"},
        {"POST", "/api/traffic/monitor/collector", false,
         "traffic_monitor_collector"},
        {"POST", "/api/traffic/monitor/import", false,
         "traffic_monitor_import"},
        {"POST", "/api/torrents/add", false, "torrents_add"},
        {"POST", "/api/torrents/bulk", false, "torrents_bulk"},
        {"POST", "/api/torrents/skip-check/precheck", false,
         "torrents_skip_check_precheck"},
        {"POST", "/api/torrents/relocate/precheck", false,
         "torrents_relocate_precheck"},
        {"GET", R"(/api/torrents/([^/]+))", true, "torrent_detail"},
        {"GET", R"(/api/torrents/([^/]+)/trackers)", true,
         "torrent_trackers"},
        {"GET", R"(/api/torrents/([^/]+)/files)", true, "torrent_files"},
        {"GET", R"(/api/torrents/([^/]+)/peers)", true, "torrent_peers"},
        {"GET", R"(/api/torrents/([^/]+)/export)", true, "torrent_export"},
    };
    // 18 per-hash torrent command paths, all sharing the same regex shape.
    for (const auto& [action, command] :
         std::vector<std::pair<const char*, const char*>>{
             {"pause", "torrent_pause"},
             {"resume", "torrent_resume"},
             {"reannounce", "torrent_reannounce"},
             {"delete", "torrent_delete"},
             {"recheck", "torrent_recheck"},
             {"skip-check", "torrent_skip_check"},
             {"super-seeding", "torrent_super_seeding"},
             {"force-start", "torrent_force_start"},
             {"limits", "torrent_limits"},
             {"share-limits", "torrent_share_limits"},
             {"location", "torrent_location"},
             {"rename", "torrent_rename"},
             {"queue", "torrent_queue"},
             {"auto-tmm", "torrent_auto_tmm"},
             {"trackers/add", "torrent_trackers_add"},
             {"trackers/remove", "torrent_trackers_remove"},
             {"files/priority", "torrent_files_priority"},
             {"rename-fs", "torrent_rename_fs"}}) {
        extension_routes.push_back(
            {"POST",
             std::string(R"(/api/torrents/([^/]+)/)") + action,
             true, command});
    }
    for (const auto& route : extension_routes) {
        add_api_route(route.method, route.pattern,
                      [this, command = std::string(route.command)](
                          const contracts::HttpRequest& request) {
                          return handle_extension_route(request, command);
                      },
                      route.regex);
    }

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

using Json = contracts::WebJson;

const Json* json_object_field(const Json& value, const char* key) {
    if (value.is_object() && value.contains(key) && value.at(key).is_object()) {
        return &value.at(key);
    }
    return nullptr;
}

const Json* json_array_field(const Json& value, const char* key) {
    if (value.is_object() && value.contains(key) && value.at(key).is_array()) {
        return &value.at(key);
    }
    return nullptr;
}

std::string json_string_field(const Json& value, const char* key) {
    if (value.is_object() && value.contains(key) &&
        value.at(key).is_string()) {
        return value.at(key).get<std::string>();
    }
    return {};
}

long long json_integer_field(const Json& value,
                             const char* key,
                             long long fallback = 0) {
    if (!value.is_object() || !value.contains(key)) return fallback;
    const Json& field = value.at(key);
    if (field.is_number_integer()) return field.get<long long>();
    if (field.is_number_float()) {
        return static_cast<long long>(field.get<double>());
    }
    return fallback;
}

struct Utf8Codepoint {
    uint32_t value = 0xFFFD;
    std::size_t width = 1;
};

Utf8Codepoint decode_utf8_codepoint(const std::string& input,
                                    std::size_t offset) {
    if (offset >= input.size()) return {};
    const auto first = static_cast<unsigned char>(input[offset]);
    if (first < 0x80) return {first, 1};

    std::size_t width = 0;
    uint32_t value = 0;
    if ((first & 0xE0) == 0xC0) {
        width = 2;
        value = first & 0x1F;
    } else if ((first & 0xF0) == 0xE0) {
        width = 3;
        value = first & 0x0F;
    } else if ((first & 0xF8) == 0xF0) {
        width = 4;
        value = first & 0x07;
    } else {
        return {0xFFFD, 1};
    }

    if (offset + width > input.size()) return {0xFFFD, input.size() - offset};
    for (std::size_t i = 1; i < width; ++i) {
        const auto continuation =
            static_cast<unsigned char>(input[offset + i]);
        if ((continuation & 0xC0) != 0x80) return {0xFFFD, width};
        value = (value << 6) | (continuation & 0x3F);
    }
    return {value, width};
}

void append_utf8_codepoint(std::string& output, uint32_t value) {
    if (value < 0x80) {
        output.push_back(static_cast<char>(value));
    } else if (value < 0x800) {
        output.push_back(static_cast<char>(0xC0 | (value >> 6)));
        output.push_back(static_cast<char>(0x80 | (value & 0x3F)));
    } else if (value < 0x10000) {
        output.push_back(static_cast<char>(0xE0 | (value >> 12)));
        output.push_back(static_cast<char>(0x80 | ((value >> 6) & 0x3F)));
        output.push_back(static_cast<char>(0x80 | (value & 0x3F)));
    } else {
        output.push_back(static_cast<char>(0xF0 | (value >> 18)));
        output.push_back(static_cast<char>(0x80 | ((value >> 12) & 0x3F)));
        output.push_back(static_cast<char>(0x80 | ((value >> 6) & 0x3F)));
        output.push_back(static_cast<char>(0x80 | (value & 0x3F)));
    }
}

bool is_unicode_whitespace(uint32_t value) {
    static constexpr uint32_t spaces[] = {
        0x0009, 0x000A, 0x000B, 0x000C, 0x000D, 0x0020,
        0x0085, 0x00A0, 0x1680, 0x2028, 0x2029, 0x202F,
        0x205F, 0x3000,
    };
    for (const uint32_t space : spaces) {
        if (value == space) return true;
    }
    return value >= 0x2000 && value <= 0x200A;
}

bool is_unicode_word(uint32_t value) {
    if (value < 0x80) {
        return std::isalnum(static_cast<unsigned char>(value)) != 0 ||
               value == '_';
    }

    // Common Unicode letter/decimal-digit ranges used by torrent names and
    // CJK search queries.  CJK punctuation (including U+3000/U+3001/U+3002)
    // intentionally falls through to the separator branch.
    static constexpr std::pair<uint32_t, uint32_t> ranges[] = {
        {0x00C0, 0x024F},  {0x0370, 0x03FF},  {0x0400, 0x04FF},
        {0x0530, 0x058F},  {0x0590, 0x05FF},  {0x0600, 0x06FF},
        {0x0700, 0x074F},  {0x0900, 0x097F},  {0x0E00, 0x0E7F},
        {0x1100, 0x11FF},  {0x3040, 0x30FF},  {0x3400, 0x4DBF},
        {0x4E00, 0x9FFF},  {0xAC00, 0xD7A3}, {0xD7B0, 0xD7C6},
        {0xF900, 0xFAFF},  {0xFF10, 0xFF19}, {0xFF21, 0xFF3A},
        {0xFF41, 0xFF5A},
    };
    for (const auto& [begin, end] : ranges) {
        if (value >= begin && value <= end) return true;
    }
    return false;
}

uint32_t lower_unicode_word(uint32_t value) {
    if (value >= 0x41 && value <= 0x5A) return value + 0x20;
    if (value >= 0xFF21 && value <= 0xFF3A) return value - 0x20;
    return value;
}

std::string normalize_search_text(const std::string& input) {
    std::string out;
    bool previous_space = false;
    for (std::size_t i = 0; i < input.size();) {
        const Utf8Codepoint codepoint = decode_utf8_codepoint(input, i);
        if (is_unicode_word(codepoint.value)) {
            append_utf8_codepoint(out, lower_unicode_word(codepoint.value));
            previous_space = false;
        } else if (!previous_space && !out.empty()) {
            out.push_back(' ');
            previous_space = true;
        }
        i += codepoint.width;
    }
    while (!out.empty() && out.back() == ' ') out.pop_back();
    return out;
}

std::pair<std::vector<std::string>, std::vector<std::string>>
parse_search_query(const std::string& query) {
    std::vector<std::string> positive;
    std::vector<std::string> negative;
    std::size_t i = 0;
    while (i < query.size()) {
        Utf8Codepoint current = decode_utf8_codepoint(query, i);
        while (i < query.size() && is_unicode_whitespace(current.value)) {
            i += current.width;
            current = decode_utf8_codepoint(query, i);
        }
        if (i >= query.size()) break;

        bool is_negative = false;
        if (query[i] == '-') {
            const Utf8Codepoint next =
                decode_utf8_codepoint(query, i + 1);
            is_negative = i + 1 < query.size() &&
                          !is_unicode_whitespace(next.value);
        }
        if (is_negative) ++i;

        std::string raw;
        if (i < query.size() && query[i] == '"') {
            ++i;
            const std::size_t end = query.find('"', i);
            if (end == std::string::npos) {
                raw = query.substr(i);
                i = query.size();
            } else {
                raw = query.substr(i, end - i);
                i = end + 1;
            }
        } else {
            const std::size_t start = i;
            Utf8Codepoint current = decode_utf8_codepoint(query, i);
            while (i < query.size() &&
                   !is_unicode_whitespace(current.value)) {
                i += current.width;
                current = decode_utf8_codepoint(query, i);
            }
            raw = query.substr(start, i - start);
        }

        const std::string term = normalize_search_text(raw);
        if (!term.empty()) {
            (is_negative ? negative : positive).push_back(term);
        }
    }
    return {std::move(positive), std::move(negative)};
}

bool term_matches_any(const std::string& term,
                      const std::vector<std::pair<std::string, std::string>>& rows) {
    for (const auto& [label, normalized] : rows) {
        (void)label;
        if (normalized.find(term) != std::string::npos) return true;
    }
    return false;
}

bool term_matches_files(const std::string& term,
                       const std::vector<std::string>& files) {
    for (const auto& file : files) {
        if (file.find(term) != std::string::npos) return true;
    }
    return false;
}

std::string first_instant_match(
    const std::vector<std::string>& positive,
    const std::vector<std::pair<std::string, std::string>>& rows) {
    for (const auto& [label, normalized] : rows) {
        for (const auto& term : positive) {
            if (normalized.find(term) != std::string::npos) return label;
        }
    }
    return {};
}

std::vector<std::pair<std::string, std::string>>
torrent_instant_rows(const Json& torrent) {
    std::vector<std::pair<std::string, std::string>> rows;
    auto add = [&](const char* label, const char* key) {
        const std::string raw = json_string_field(torrent, key);
        if (!raw.empty()) {
            rows.emplace_back(label, normalize_search_text(raw));
        }
    };

    add("name", "name");
    add("site", "tracker_name");
    add("tracker", "tracker");
    add("category", "category");
    add("path", "save_path");
    add("path", "content_path");
    add("hash", "hash");
    add("hash", "hash_v1");
    add("hash", "infohash_v1");
    add("hash", "infohash_v2");

    if (const Json* tags = json_array_field(torrent, "tags")) {
        for (const Json& tag : *tags) {
            if (tag.is_string()) {
                const std::string value = tag.get<std::string>();
                if (!value.empty()) {
                    rows.emplace_back("tag", normalize_search_text(value));
                }
            }
        }
    }

    return rows;
}

std::vector<std::string> torrent_file_rows(const Json& torrent) {
    std::vector<std::string> files;
    const Json* raw_files = json_array_field(torrent, "files");
    if (!raw_files) return files;

    for (const Json& file : *raw_files) {
        std::string path;
        if (file.is_string()) {
            path = file.get<std::string>();
        } else if (file.is_object()) {
            path = json_string_field(file, "path");
            if (path.empty()) path = json_string_field(file, "name");
            if (path.empty()) path = json_string_field(file, "file_name");
        }
        if (!path.empty()) files.push_back(normalize_search_text(path));
    }
    return files;
}

// ---- B4 typed-record projections (real store-backed read model) -----------
// The non-state routes read the typed Torrent records directly; the 49-field
// row JSON is built only for the search results that matched.  Field names,
// order and defaults mirror apps/auto_qb/app.cpp build_member_row/build_seed_row
// (issue 1038 P2): webui 模块不链接 app 层，这里保持同构投影；C 类无源字段
// 按 Python 缺省诚实落默认，不伪造判定。

namespace {
Json row_quantum(const std::string& field, std::int64_t value) {
    if (value < 0) return Json(value);
    static const std::set<std::string> quantum_fields = {
        "seeding_time", "eta", "time_active", "last_activity"};
    if (quantum_fields.count(field)) return Json(value / 60 * 60);
    return Json(value);
}
double row_round(double value, int digits) {
    const double scale = std::pow(10.0, digits);
    return std::round(value * scale) / scale;
}
std::string row_kind(const contracts::Torrent& t) {
    const std::string& s = t.state;
    if (s == "error" || s == "missingFiles") return "error";
    if (s.rfind("checking", 0) == 0) return "checking";
    if (s.rfind("moving", 0) == 0 || s == "allocating") return "moving";
    if (s.rfind("stopped", 0) == 0 || s.rfind("paused", 0) == 0) return "paused";
    if (s.rfind("downloading", 0) == 0 || s.rfind("stalledDL", 0) == 0 ||
        (s.size() >= 2 && s.compare(s.size() - 2, 2, "DL") == 0)) {
        return "downloading";
    }
    if (s.rfind("uploading", 0) == 0 || s.rfind("stalledUP", 0) == 0 ||
        (s.size() >= 2 && s.compare(s.size() - 2, 2, "UP") == 0)) {
        return "seeding";
    }
    return "other";
}
std::string row_error_reason(const contracts::Torrent& t) {
    if (t.state == "missingFiles") return "文件丢失";
    if (t.state == "error") return "错误";
    return "";
}
}  // namespace

// Python `_member_view` 对齐的成员段（截止 occ_key）；/api/state 的完整 seed 行
// 在此基础上再叠扩展段（见 torrent_web_json_local）。/api/search 结果行只取成员段。
Json torrent_web_member_json_local(const contracts::Torrent& torrent) {
    Json item;
    const std::string hash =
        torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1;

    // 无 conf 上下文：site 回落 Unknown；未匹配且非虚拟 tracker 标 no_site_conf。
    const bool virtual_url = is_virtual_tracker_url(torrent.tracker);
    std::string alert;
    std::string alert_msg;
    if (!virtual_url) {
        alert = "no_site_conf";
        alert_msg = "站点未在配置中";
    }

    item["hash"] = hash;
    item["name"] = torrent.name;
    item["site"] = "Unknown";
    item["state"] = torrent.state;
    item["kind"] = row_kind(torrent);
    item["error_reason"] = row_error_reason(torrent);
    item["site_alert"] = alert;
    item["site_alert_msg"] = alert_msg;
    // typed 行基底落 false; 代际标志由 /api/search 投影经 site_provisional_provider 回写
    // (空 hook = false, 后代口径)。基底函数本身不带代际上下文, 不读站点/告警 conf。
    item["site_provisional"] = false;
    item["dlspeed"] = torrent.download_speed;
    item["upspeed"] = torrent.upload_speed;
    item["uploaded"] = torrent.uploaded;
    item["size"] = torrent.size;
    item["save_path"] = torrent.save_path;
    item["relocate"] = nullptr;

    Json tags = Json::array();
    for (const std::string& tag : torrent.tags) tags.push_back(tag);
    item["tags"] = std::move(tags);

    item["category"] = torrent.category;
    item["progress"] = row_round(torrent.progress, 4);
    item["seeding_time"] = row_quantum("seeding_time", torrent.seeding_time);
    item["ratio"] = row_round(torrent.ratio, 3);
    item["added_on"] = torrent.added_on;
    item["eta"] = row_quantum("eta", torrent.eta);
    item["downloaded"] = torrent.downloaded;
    item["amount_left"] = torrent.amount_left;
    item["last_activity"] = row_quantum("last_activity", torrent.last_activity);
    item["time_active"] = row_quantum("time_active", torrent.time_active);
    item["completion_on"] = torrent.completion_on;
    item["availability"] = row_round(torrent.availability, 2);
    item["dl_limit"] = torrent.dl_limit;
    item["up_limit"] = torrent.up_limit;
    item["tracker"] = torrent.tracker;
    item["infohash_v1"] = torrent.hash_v1;
    item["infohash_v2"] = torrent.hash_v2;
    item["seen_complete"] = torrent.seen_complete;

    // HR 21 字段：无源，全空默认。
    item["hr_tag"] = "";
    item["hr_tag_done"] = "";
    item["hr_category"] = "";
    item["hr_category_done"] = "";
    item["hr_triggered"] = false;
    item["hr_satisfied"] = false;
    item["hr_excluded"] = false;
    item["hr_excluded_by"] = "";
    item["hr_req_time"] = 0;
    item["hr_req_ratio"] = 0.0;
    item["hr_state"] = "";
    item["hr_state_text"] = "";
    item["hr_reason"] = "";
    item["hr_safety"] = "";
    item["hr_safety_text"] = "";
    item["hr_safety_src"] = "";
    item["hr_site_lane"] = "";
    item["hr_site_need"] = "";
    item["hr_site_remain"] = "";
    item["hr_site_ratio"] = "";
    item["hr_site_dl"] = "";

    item["num_seeds"] = torrent.num_seeds;
    item["num_leechs"] = torrent.num_leechs;
    item["num_complete"] = torrent.num_complete;
    item["num_incomplete"] = torrent.num_incomplete;
    item["occ_key"] = nullptr;
    return item;
}

Json torrent_web_json_local(const contracts::Torrent& torrent) {
    Json item = torrent_web_member_json_local(torrent);

    // seed 扩展段。
    item["total_size"] = torrent.total_size;
    item["max_ratio"] = torrent.max_ratio;
    item["max_seeding_time"] = torrent.max_seeding_time;
    item["max_inactive_seeding_time"] = torrent.max_inactive_seeding_time;
    item["trackers_count"] = torrent.trackers_count;
    item["seq_dl"] = torrent.seq_dl;
    item["f_l_piece_prio"] = torrent.f_l_piece_prio;
    item["auto_tmm"] = torrent.auto_tmm;
    item["force_start"] = torrent.force_start;
    item["super_seeding"] = torrent.super_seeding;
    item["priority"] = torrent.priority;
    item["private"] = torrent.is_private;
    item["comment"] = torrent.comment;
    item["created_by"] = torrent.created_by;
    item["creation_date"] = torrent.creation_date;
    item["has_metadata"] = torrent.has_metadata;
    item["piece_size"] = torrent.piece_size;
    item["pieces_have"] = torrent.pieces_have;
    item["pieces_num"] = torrent.pieces_num;
    item["total_wasted"] = torrent.total_wasted;
    item["connections_count"] = torrent.connections_count;
    item["connections_limit"] = torrent.connections_limit;
    item["reannounce"] = torrent.reannounce;
    item["reannounce_in"] = torrent.reannounce_in;
    item["has_tracker_error"] = torrent.has_tracker_error;
    item["has_tracker_warning"] = torrent.has_tracker_warning;
    item["has_other_announce_error"] = torrent.has_other_announce_error;
    item["content_path"] = torrent.content_path;
    item["download_path"] = torrent.download_path;
    item["root_path"] = torrent.root_path;
    item["popularity"] = torrent.popularity;
    item["downloaded_session"] = torrent.downloaded_session;
    item["uploaded_session"] = torrent.uploaded_session;
    return item;
}

// /api/search 结果行允许的成员键（对齐 torrent_web_member_json_local；B3）。
// DOM 兜底路径把快照里的整行 JSON 裁到这一成员段，不带 seed 扩展段。
const std::array<const char*, 60> kSearchMemberFields = {
    "hash", "name", "site", "state", "kind", "error_reason", "site_alert",
    "site_alert_msg", "site_provisional", "dlspeed", "upspeed", "uploaded",
    "size", "save_path", "relocate", "tags", "category", "progress",
    "seeding_time", "ratio", "added_on", "eta", "downloaded", "amount_left",
    "last_activity", "time_active", "completion_on", "availability",
    "dl_limit", "up_limit", "tracker", "infohash_v1", "infohash_v2",
    "seen_complete",
    "hr_tag", "hr_tag_done", "hr_category", "hr_category_done", "hr_triggered",
    "hr_satisfied", "hr_excluded", "hr_excluded_by", "hr_req_time",
    "hr_req_ratio", "hr_state", "hr_state_text", "hr_reason", "hr_safety",
    "hr_safety_text", "hr_safety_src", "hr_site_lane", "hr_site_need",
    "hr_site_remain", "hr_site_ratio", "hr_site_dl",
    "num_seeds", "num_leechs", "num_complete", "num_incomplete", "occ_key"
};

Json torrent_member_json_from_json(const Json& raw) {
    Json out = Json::object();
    for (const char* key : kSearchMemberFields) {
        const auto it = raw.find(key);
        if (it != raw.end()) out[key] = *it;
    }
    return out;
}

std::vector<std::pair<std::string, std::string>>
torrent_instant_rows(const contracts::Torrent& torrent) {
    std::vector<std::pair<std::string, std::string>> rows;
    auto add = [&](const char* label, const std::string& raw) {
        if (!raw.empty()) rows.emplace_back(label, normalize_search_text(raw));
    };
    add("name", torrent.name);
    add("tracker", torrent.tracker);
    add("category", torrent.category);
    add("path", torrent.save_path);
    add("path", torrent.content_path);
    add("hash", torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1);
    add("hash", torrent.hash_v1);
    for (const std::string& tag : torrent.tags) {
        if (!tag.empty()) rows.emplace_back("tag", normalize_search_text(tag));
    }
    return rows;
}

bool parse_bool_query(const std::string& value, bool& result) {
    static const std::map<std::string, bool> accepted = {
        {"true", true}, {"1", true}, {"yes", true}, {"on", true},
        {"false", false}, {"0", false}, {"no", false}, {"off", false},
    };
    const auto it = accepted.find(lower_ascii(value));
    if (it == accepted.end()) return false;
    result = it->second;
    return true;
}

std::string regex_escape_literal(const std::string& input) {
    static const std::string special = R"(\^$.|?*+()[]{}\ )";
    std::string out;
    out.reserve(input.size() * 2);
    for (char ch : input) {
        if (ch == '\\' || special.find(ch) != std::string::npos) {
            out.push_back('\\');
        }
        out.push_back(ch);
    }
    return out;
}

std::string episode_tag_pattern(const std::string& template_value) {
    static const std::array<std::string, 2> placeholders = {
        "${episode_first}", "${episode_last}"};

    std::string pattern;
    std::size_t cursor = 0;
    while (cursor < template_value.size()) {
        std::size_t nearest = std::string::npos;
        std::size_t token_size = 0;
        for (const std::string& token : placeholders) {
            const std::size_t pos = template_value.find(token, cursor);
            if (pos != std::string::npos && pos < nearest) {
                nearest = pos;
                token_size = token.size();
            }
        }

        if (nearest == std::string::npos) {
            pattern += regex_escape_literal(
                template_value.substr(cursor));
            break;
        }

        pattern += regex_escape_literal(
            template_value.substr(cursor, nearest - cursor));
        pattern += R"(\d+)";
        cursor = nearest + token_size;
    }
    return pattern;
}

struct AutoTagRules {
    std::set<std::string> exact;
    std::vector<std::regex> patterns;
};

AutoTagRules build_auto_tag_rules(
    const contracts::ConfigView* config,
    const contracts::WebJson* tree = nullptr) {
    AutoTagRules rules;
    if (config) {
        for (const auto& tracker : config->trackers) {
            for (const std::string& tag : tracker.tags) {
                if (!tag.empty()) rules.exact.insert(tag);
            }
        }
    }

    // HR auto-tag config fields (Python auto_managed_tag_rules / replace_vars /
    // load_tracker_hr): site hr overrides global config.hr by key presence
    // (including empty-string override), and ${required_seeding_time} expands
    // from hr.required_seeding_time normalized as strip().upper().
    if (tree && tree->is_object() && tree->contains("config") &&
        (*tree).at("config").is_object()) {
        const Json& config_obj = (*tree).at("config");
        const Json* global_hr = json_object_field(config_obj, "hr");
        if (config_obj.contains("trackers") &&
            config_obj.at("trackers").is_object()) {
            for (auto it = config_obj.at("trackers").begin();
                 it != config_obj.at("trackers").end(); ++it) {
                if (!it.value().is_object()) continue;
                if (const Json* tags = json_array_field(it.value(), "tags")) {
                    for (const Json& tag : *tags) {
                        if (tag.is_string() && !tag.get<std::string>().empty()) {
                            rules.exact.insert(tag.get<std::string>());
                        }
                    }
                }
                const Json* hr = json_object_field(it.value(), "hr");
                std::string seeding;
                if (hr && hr->contains("required_seeding_time") &&
                    (*hr).at("required_seeding_time").is_string()) {
                    seeding = (*hr).at("required_seeding_time")
                                  .get<std::string>();
                    auto is_space = [](unsigned char c) {
                        return c == ' ' || c == '\t' || c == '\r' || c == '\n';
                    };
                    while (!seeding.empty() &&
                           is_space(static_cast<unsigned char>(seeding.front())))
                        seeding.erase(seeding.begin());
                    while (!seeding.empty() &&
                           is_space(static_cast<unsigned char>(seeding.back())))
                        seeding.pop_back();
                    for (char& c : seeding) {
                        if (c >= 'a' && c <= 'z')
                            c = static_cast<char>(c - 'a' + 'A');
                    }
                }
                // Python auto_managed_tag_rules only visits trackers with an
                // hr section (loaders.py gates load_tracker_hr on "hr" in tdata),
                // so global config.hr must not apply to trackers without hr.
                if (hr) {
                    static const std::string kPlaceholder = "${required_seeding_time}";
                    for (const char* key : {"add_tag", "add_tag_for_satisfied"}) {
                        const Json* source = nullptr;
                        if (hr->contains(key)) source = hr;
                        else if (global_hr && global_hr->contains(key)) source = global_hr;
                        if (!source) continue;
                        std::string tag = json_string_field(*source, key);
                        if (tag.empty()) continue;
                        if (!seeding.empty()) {
                            std::size_t pos = 0;
                            while ((pos = tag.find(kPlaceholder, pos)) !=
                                   std::string::npos) {
                                tag.replace(pos, kPlaceholder.size(), seeding);
                                pos += seeding.size();
                            }
                        }
                        if (!tag.empty()) rules.exact.insert(tag);
                    }
                }
            }
        }
    }

    if (config && config->add_episode_tags.enabled) {
        for (const std::string& template_value : {
                 config->add_episode_tags.add_tag_single,
                 config->add_episode_tags.add_tag_multi}) {
            if (template_value.empty()) continue;
            const std::string pattern =
                episode_tag_pattern(template_value);
            try {
                rules.patterns.emplace_back(pattern);
            } catch (const std::regex_error&) {
                // A malformed configured template must not make tag listing
                // fail for every request.  Exact tags remain effective.
            }
        }
    }
    return rules;
}

bool tag_is_auto_managed(const std::string& tag,
                         const AutoTagRules& rules,
                         std::string& error) {
    if (rules.exact.count(tag) != 0) return true;
    for (const std::regex& pattern : rules.patterns) {
        try {
            if (std::regex_match(tag, pattern)) return true;
        } catch (const std::regex_error& e) {
            error = e.what();
            return false;
        }
    }
    return false;
}

Json speed_limit_object(const Json& parent, const char* key) {
    const Json* object = json_object_field(parent, key);
    if (!object) return nullptr;

    // Python's qB adapter normalizes current/alternative limits to KiB/s
    // using qB's upload_limit/download_limit names.
    const char* upload_key = "upload_limit";
    const char* download_key = "download_limit";
    if (!object->contains(upload_key) ||
        !object->contains(download_key) ||
        !object->at(upload_key).is_number() ||
        !object->at(download_key).is_number()) {
        // Keep tolerant of C++ snapshot variants while preserving the Python
        // response field names below.
        upload_key = "upload_kib";
        download_key = "download_kib";
        if (!object->contains(upload_key) ||
            !object->contains(download_key) ||
            !object->at(upload_key).is_number() ||
            !object->at(download_key).is_number()) {
            return nullptr;
        }
    }

    Json out;
    out["upload_limit"] = json_integer_field(*object, upload_key);
    out["download_limit"] = json_integer_field(*object, download_key);
    return out;
}

Json curve_target_object(const Json& parent) {
    Json out;
    const Json* source = json_object_field(parent, "curve_target");
    for (const char* direction : {"upload_kib", "download_kib"}) {
        if (source && source->contains(direction) &&
            source->at(direction).is_number()) {
            out[direction] = json_integer_field(*source, direction);
        } else {
            out[direction] = nullptr;
        }
    }
    return out;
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
    // RFC 7232 §2.3.2 weak comparison for If-None-Match: compare opaque tags
    // after stripping any optional W/ prefix from both sides.
    const auto strip_weak = [](const std::string& tag) -> std::string_view {
        if (tag.size() >= 2 && tag[0] == 'W' && tag[1] == '/') {
            return std::string_view(tag).substr(2);
        }
        return tag;
    };
    const std::string_view opaque_etag = strip_weak(etag);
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
        if (token == "*") return true;
        if (!token.empty() && strip_weak(token) == opaque_etag) return true;
        if (comma == std::string::npos) break;
        start = comma + 1;
    }
    return false;
}

// Server-Timing (D3, diagnostic only): milliseconds spent generating (or
// serializing) this response body. Cache hits and 304 responses report 0.000.
std::string state_server_timing(double elapsed_ms) {
    const double clamped = elapsed_ms < 0.0 ? 0.0 : elapsed_ms;
    const long long micros = static_cast<long long>(clamped * 1000.0 + 0.5);
    std::string frac = std::to_string(micros % 1000);
    while (frac.size() < 3) frac.insert(frac.begin(), '0');
    return "state;dur=" + std::to_string(micros / 1000) + "." + frac;
}

}  // namespace

contracts::WebJson torrent_web_json(const contracts::Torrent& torrent) {
    return torrent_web_json_local(torrent);
}

contracts::HttpResponse WebuiModule::handle_status(
    const contracts::HttpRequest&) {
    const auto light = read_model_->state_light_view();
    contracts::WebJson snapshot =
        light.snapshot.is_object() ? light.snapshot : contracts::WebJson::object();
    return json_response(
        200, build_status_payload(snapshot, version_));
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
    // Shared immutable bodies (plan cpp-acceptance-perf B2): cache hits copy
    // the pointers, HttpResponse.body copies once on the way out.
    std::shared_ptr<const std::string> raw_body;
    std::shared_ptr<const std::string> gzip_body;
    std::string etag;
    int status_code = 200;
    double server_ms = 0.0;

    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        cache_key.revision = read_model_->state_revision();
        auto cached = state_cache_.find(cache_key);
        if (cached != state_cache_.end()) {
            touch_state_cache(cached);
            etag = cached->second.etag;
            if (etag_matches(if_none_match, etag)) {
                status_code = 304;
            } else {
                raw_body = cached->second.raw;
                gzip_body = cached->second.gzip;
            }
        } else {
            const auto generate_start = std::chrono::steady_clock::now();
            // One read (review F4): the DOM and the typed rows come from the
            // same store snapshot, so the tracker's baseline and the rows the
            // writer serializes are the same generation.
            contracts::WebStateView state = read_model_->state_view();
            if (!state.snapshot.is_object()) {
                state.snapshot = contracts::WebJson::object();
            }
            const contracts::WebJson& snapshot = state.snapshot;

            const std::int64_t actual_revision =
                state_revision_from_snapshot(snapshot);
            if (actual_revision != cache_key.revision) {
                cache_key.revision = actual_revision;
            }
            if (cached_state_revision_ != cache_key.revision) {
                clear_state_cache();
                cached_state_revision_ = cache_key.revision;
            }

            // B1: a read model with typed rows takes the direct writer (no
            // merged DOM, no whole copy, redaction inlined).  The DOM path
            // serves synthetic models and snapshots the writer does not
            // model; that includes invalid UTF-8, where its dump throws the
            // historical nlohmann error.
            std::optional<std::string> body;
            if (state.rows && state_body_direct_shape(snapshot)) {
                const contracts::WebJson head = state_tracker_->apply(
                    cache_key.revision, snapshot, query.view, query.rid,
                    /*include_full_arrays=*/false);
                body = write_state_body(StateBodyParts{
                    snapshot, build_state_status(snapshot, version_), head,
                    *state.rows, query.view});
            }
            if (!body) {
                // Repeating apply() for the same revision returns the same
                // fragment without ingesting the snapshot twice.
                const contracts::WebJson group_state = state_tracker_->apply(
                    cache_key.revision, snapshot, query.view, query.rid,
                    /*include_full_arrays=*/true);
                body = json_dump(
                    build_state_response(snapshot, group_state, version_));
            }
            raw_body =
                std::make_shared<const std::string>(std::move(*body));
            etag = "W/\"" + fnv1a_64_hex(*raw_body) + "\"";

            StateCacheEntry entry;
            entry.raw = raw_body;
            entry.etag = etag;
            insert_state_cache(cache_key, std::move(entry));
            server_ms = std::chrono::duration<double, std::milli>(
                            std::chrono::steady_clock::now() - generate_start)
                            .count();
        }
    }

    if (status_code == 304) {
        contracts::HttpResponse response;
        response.status = 304;
        response.body.clear();
        response.content_type = "";
        response.headers["ETag"] = etag;
        response.headers["Vary"] = "Accept-Encoding";
        response.headers["Server-Timing"] = state_server_timing(server_ms);
        // No Content-Encoding: a 304 never carries a gzip body (as before).
        return response;
    }

    // B2: gzip is built on demand, once per entry, outside the lock.  Only
    // cached when it fits the byte budget; the response uses it either way.
    if (wants_gzip && raw_body && raw_body->size() >= 1024 && !gzip_body) {
        auto built = std::make_shared<const std::string>(
            options_.gzip_builder(*raw_body));
        std::lock_guard<std::mutex> lock(state_mutex_);
        const auto cached = state_cache_.find(cache_key);
        // Mount only next to the very body this response sends (review F2):
        // between the two locks the entry may have been evicted and
        // re-created under the same key with another body; a gzip of the
        // old body must never sit next to a new raw: the entry's ETag would
        // no longer describe what a gzip-accepting client receives.
        if (cached != state_cache_.end() && cached->second.raw == raw_body &&
            !cached->second.gzip &&
            state_cache_bytes_ + built->capacity() <=
                options_.state_cache_byte_budget) {
            cached->second.gzip = built;
            state_cache_bytes_ += built->capacity();
        }
        gzip_body = std::move(built);
    }

    const bool send_gzip = wants_gzip && gzip_body != nullptr;
    contracts::HttpResponse response;
    response.status = 200;
    response.content_type = "application/json; charset=utf-8";
    response.body = send_gzip ? *gzip_body : *raw_body;
    response.headers["ETag"] = etag;
    response.headers["Vary"] = "Accept-Encoding";
    response.headers["Server-Timing"] = state_server_timing(server_ms);
    if (send_gzip) {
        response.headers["Content-Encoding"] = "gzip";
        response.headers["Content-Length"] =
            std::to_string(gzip_body->size());
    }
    return response;
}

contracts::HttpResponse WebuiModule::handle_groups(
    const contracts::HttpRequest&) {
    if (!read_model_) {
        return json_response(500, error_body("read model unavailable",
                                             "read_model_unavailable"));
    }

    const auto light = read_model_->state_light_view();

    // issue 1038 P2: 分组口径与 /api/state DOM 投影一致（GroupKey 派生）。typed 与
    // DOM 两路都返回快照里已投影好的 groups，不再在本处理器按 category 二次聚合，
    // 保证 real==dom。
    Json groups = Json::array();
    Json snapshot = light.snapshot.is_object() ? light.snapshot : Json::object();
    if (const Json* raw = json_array_field(snapshot, "groups")) {
        groups = *raw;
    }
    return json_response(200, {{"groups", std::move(groups)}});
}

contracts::HttpResponse WebuiModule::handle_search(
    const contracts::HttpRequest& request) {
    if (!read_model_) {
        return json_response(500, error_body("read model unavailable",
                                             "read_model_unavailable"));
    }

    const std::string query =
        request.query.count("q") ? request.query.at("q") : "";
    const auto [positive, negative] = parse_search_query(query);
    const bool negative_only = positive.empty() && !negative.empty();

    const auto light = read_model_->state_light_view();
    Json snapshot = light.snapshot.is_object() ? light.snapshot : Json::object();

    long long revision = 0;
    if (snapshot.contains("search_rev") &&
        snapshot.at("search_rev").is_number()) {
        revision = snapshot.at("search_rev").get<long long>();
    } else if (const Json* status = json_object_field(snapshot, "status");
               status && status->contains("search_rev") &&
               status->at("search_rev").is_number()) {
        revision = status->at("search_rev").get<long long>();
    } else if (snapshot.contains("state_version") &&
               snapshot.at("state_version").is_number()) {
        revision = snapshot.at("state_version").get<long long>();
    }

    if (positive.empty()) {
        Json response;
        response["results"] = Json::array();
        response["building"] = false;
        response["negative_only"] = negative_only;
        response["rev"] = revision;
        return json_response(200, response);
    }

    std::optional<long long> limit;
    if (request.query.count("limit")) {
        const std::string raw_limit = request.query.at("limit");
        try {
            std::size_t consumed = 0;
            const long long parsed = std::stoll(raw_limit, &consumed);
            if (consumed != raw_limit.size() || parsed < 0) throw std::exception();
            limit = parsed;
        } catch (...) {
            Json error = error_body(
                "limit must be a non-negative integer", "invalid_limit");
            error["detail"] = Json::array({{
                {"loc", Json::array({"query", "limit"})},
                {"msg", "limit must be a non-negative integer"},
                {"type", "int_parsing"},
            }});
            return json_response(400, error);
        }
    }

    struct MatchedTorrent {
        Json row;
        int rank = 0;
        std::string by;
        std::string name;
        std::string hash;
    };
    std::vector<MatchedTorrent> matched;

    if (light.rows) {
        // Typed path (B4): match against the typed records; the 49-field row
        // JSON is built only for the matches below.
        // 每请求文件清单取数预算: Python 在主循环增量建搜索索引(SEARCH_INDEX_BUILD_
        // BUDGET); C++ 暂以单飞 + 本预算兜底, 超预算的记录按无文件清单处理, 不阻塞
        // 本请求, instant 字段匹配不受影响。
        constexpr std::size_t kSearchFilesFetchBudget = 16;
        std::size_t files_fetched = 0;
        for (const contracts::Torrent& torrent : *light.rows) {
            const auto instant = torrent_instant_rows(torrent);
            const std::string hash =
                torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1;
            std::vector<std::string> files;
            if (options_.search_files_for_hash &&
                files_fetched < kSearchFilesFetchBudget) {
                ++files_fetched;
                for (const std::string& raw :
                     options_.search_files_for_hash(hash)) {
                    const std::string normalized = normalize_search_text(raw);
                    if (!normalized.empty()) files.push_back(normalized);
                }
            }

            bool excluded = false;
            for (const std::string& term : negative) {
                if (term_matches_any(term, instant) ||
                    term_matches_files(term, files)) {
                    excluded = true;
                    break;
                }
            }
            if (excluded) continue;

            // Python search semantics are per positive term.  Each term may
            // be satisfied by either an immediate torrent field or a file
            // path; it is incorrect to require every term to match the same
            // candidate family.  A term found only in files still makes the
            // result a file-index fallback.
            bool all_terms_match = true;
            bool all_terms_instant = true;
            for (const std::string& term : positive) {
                const bool in_instant = term_matches_any(term, instant);
                const bool in_files = term_matches_files(term, files);
                if (!in_instant && !in_files) {
                    all_terms_match = false;
                    break;
                }
                if (!in_instant) all_terms_instant = false;
            }
            if (!all_terms_match) continue;

            std::string by;
            int rank = 0;
            if (all_terms_instant) {
                by = first_instant_match(positive, instant);
            } else {
                by = "file";
                rank = 1;
            }

            MatchedTorrent item;
            item.row = torrent_web_member_json_local(torrent);
            if (options_.hr_fragment_projection) {
                const contracts::WebJson hr_fragment = options_.hr_fragment_projection(torrent);
                if (hr_fragment.is_object()) {
                    for (const auto& [key, value] : hr_fragment.items()) {
                        item.row[key] = value;
                    }
                }
            }
            if (options_.health_fragment_projection) {
                const contracts::WebJson health_fragment =
                    options_.health_fragment_projection(torrent);
                if (health_fragment.is_object()) {
                    for (const auto& [key, value] : health_fragment.items()) {
                        item.row[key] = value;
                    }
                }
            }
            if (options_.relocate_fragment_projection) {
                const contracts::WebJson relocate_fragment =
                    options_.relocate_fragment_projection(torrent);
                if (relocate_fragment.is_object()) {
                    item.row["relocate"] = relocate_fragment;
                }
            }
            if (options_.site_provisional_provider) {
                item.row["site_provisional"] = options_.site_provisional_provider();
            }
            item.row["by"] = by;
            // Matching above deliberately uses the raw tracker/URL values.
            // Credential-bearing URLs are masked only in HTTP output.
            mask_search_credentials(item.row);
            item.rank = rank;
            item.by = by;
            item.name = torrent.name;
            item.hash = torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1;
            matched.push_back(std::move(item));
        }
    } else {
        const Json* torrents = json_array_field(snapshot, "torrents");
        if (torrents) {
            for (const Json& torrent : *torrents) {
                if (!torrent.is_object()) continue;

                const auto instant = torrent_instant_rows(torrent);
                const auto files = torrent_file_rows(torrent);

                bool excluded = false;
                for (const std::string& term : negative) {
                    if (term_matches_any(term, instant) ||
                        term_matches_files(term, files)) {
                        excluded = true;
                        break;
                    }
                }
                if (excluded) continue;

                bool all_terms_match = true;
                bool all_terms_instant = true;
                for (const std::string& term : positive) {
                    const bool in_instant = term_matches_any(term, instant);
                    const bool in_files = term_matches_files(term, files);
                    if (!in_instant && !in_files) {
                        all_terms_match = false;
                        break;
                    }
                    if (!in_instant) all_terms_instant = false;
                }
                if (!all_terms_match) continue;

                std::string by;
                int rank = 0;
                if (all_terms_instant) {
                    by = first_instant_match(positive, instant);
                } else {
                    by = "file";
                    rank = 1;
                }

                MatchedTorrent item;
                item.row = torrent_member_json_from_json(torrent);
                item.row["by"] = by;
                mask_search_credentials(item.row);
                item.rank = rank;
                item.by = by;
                item.name = json_string_field(torrent, "name");
                item.hash = json_string_field(torrent, "hash");
                if (item.hash.empty()) {
                    item.hash = json_string_field(torrent, "hash_v1");
                }
                matched.push_back(std::move(item));
            }
        }
    }

    std::sort(matched.begin(), matched.end(),
              [](const MatchedTorrent& lhs, const MatchedTorrent& rhs) {
                  if (lhs.rank != rhs.rank) return lhs.rank < rhs.rank;
                  if (lhs.name != rhs.name) return lhs.name < rhs.name;
                  return lhs.hash < rhs.hash;
              });

    Json results = Json::array();
    for (std::size_t i = 0; i < matched.size(); ++i) {
        if (limit.has_value() && *limit == 0) break;
        if (limit.has_value() &&
            i >= static_cast<std::size_t>(*limit)) {
            break;
        }
        results.push_back(std::move(matched[i].row));
    }

    Json response;
    response["results"] = std::move(results);
    response["building"] = false;
    response["negative_only"] = false;
    response["rev"] = revision;
    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_stats(
    const contracts::HttpRequest& request) {
    if (!read_model_) {
        return json_response(500, error_body("read model unavailable",
                                             "read_model_unavailable"));
    }

    // Python 契约: 默认 /api/stats 仅回 {server} (state.py api_stats)。下列聚合块
    // (种子状态计数/分类标签计数/流量小计) 是 C++ 内部观测与验收探针扩展, 需显式
    // `?detail=1` 才输出; 共享前端只消费 server, 不读聚合键。
    bool detail = false;
    if (request.query.count("detail")) {
        if (!parse_bool_query(request.query.at("detail"), detail)) {
            Json error = error_body(
                "Input should be a valid boolean, unable to interpret input",
                "bool_parsing");
            error["detail"] = Json::array({{
                {"loc", Json::array({"query", "detail"})},
                {"msg",
                 "Input should be a valid boolean, unable to interpret input"},
                {"type", "bool_parsing"},
            }});
            return json_response(422, error);
        }
    }

    const auto light = read_model_->state_light_view();
    Json snapshot = light.snapshot.is_object() ? light.snapshot : Json::object();

    Json category_counts = Json::object();
    Json tag_counts = Json::object();

    if (const Json* categories = json_object_field(snapshot, "categories")) {
        for (auto it = categories->begin(); it != categories->end(); ++it) {
            category_counts[it.key()] = 0;
        }
    }
    if (const Json* tags = json_array_field(snapshot, "tags")) {
        for (const Json& tag : *tags) {
            if (tag.is_string()) tag_counts[tag.get<std::string>()] = 0;
        }
    }

    long long total = 0;
    long long paused = 0;
    long long downloading = 0;
    long long uploading = 0;
    long long errors = 0;
    long long downloaded = 0;
    long long uploaded = 0;
    long long download_speed = 0;
    long long upload_speed = 0;
    long long download_limit = 0;
    long long upload_limit = 0;
    bool has_download_speed = false;
    bool has_upload_speed = false;
    bool has_downloaded = false;
    bool has_uploaded = false;
    bool has_download_limit = false;
    bool has_upload_limit = false;

    if (light.rows) {
        for (const contracts::Torrent& torrent : *light.rows) {
            ++total;

            const std::string state = lower_ascii(torrent.state);
            const bool is_paused = state.find("pause") != std::string::npos;
            if (is_paused) ++paused;
            if (state.find("download") != std::string::npos) ++downloading;
            if (state.find("upload") != std::string::npos ||
                state.find("seeding") != std::string::npos) {
                ++uploading;
            }
            if (state.find("error") != std::string::npos ||
                state.find("missing") != std::string::npos) {
                ++errors;
            }

            if (!torrent.category.empty()) {
                if (!category_counts.contains(torrent.category)) {
                    category_counts[torrent.category] = 0;
                }
                category_counts[torrent.category] =
                    category_counts[torrent.category].get<long long>() + 1;
            }
            for (const std::string& tag : torrent.tags) {
                if (tag.empty()) continue;
                if (!tag_counts.contains(tag)) tag_counts[tag] = 0;
                tag_counts[tag] = tag_counts[tag].get<long long>() + 1;
            }

            downloaded += torrent.downloaded;
            has_downloaded = true;
            uploaded += torrent.uploaded;
            has_uploaded = true;
            download_speed += torrent.download_speed;
            has_download_speed = true;
            upload_speed += torrent.upload_speed;
            has_upload_speed = true;
            download_limit += torrent.dl_limit;
            has_download_limit = true;
            upload_limit += torrent.up_limit;
            has_upload_limit = true;
        }
    } else {
        const Json* torrents = json_array_field(snapshot, "torrents");
        if (torrents) {
            for (const Json& torrent : *torrents) {
                if (!torrent.is_object()) continue;
                ++total;

                const std::string state =
                    lower_ascii(json_string_field(torrent, "state"));
                const bool is_paused = state.find("pause") != std::string::npos;
                if (is_paused) ++paused;
                if (state.find("download") != std::string::npos) ++downloading;
                if (state.find("upload") != std::string::npos ||
                    state.find("seeding") != std::string::npos) {
                    ++uploading;
                }
                if (state.find("error") != std::string::npos ||
                    state.find("missing") != std::string::npos) {
                    ++errors;
                }

                const std::string category =
                    json_string_field(torrent, "category");
                if (!category.empty()) {
                    if (!category_counts.contains(category)) {
                        category_counts[category] = 0;
                    }
                    category_counts[category] =
                        category_counts[category].get<long long>() + 1;
                }

                if (const Json* tags = json_array_field(torrent, "tags")) {
                    for (const Json& tag : *tags) {
                        if (!tag.is_string()) continue;
                        const std::string name = tag.get<std::string>();
                        if (name.empty()) continue;
                        if (!tag_counts.contains(name)) tag_counts[name] = 0;
                        tag_counts[name] =
                            tag_counts[name].get<long long>() + 1;
                    }
                }

                if (torrent.contains("downloaded") &&
                    torrent.at("downloaded").is_number()) {
                    downloaded += json_integer_field(torrent, "downloaded");
                    has_downloaded = true;
                }
                if (torrent.contains("uploaded") &&
                    torrent.at("uploaded").is_number()) {
                    uploaded += json_integer_field(torrent, "uploaded");
                    has_uploaded = true;
                }
                if (torrent.contains("download_speed") &&
                    torrent.at("download_speed").is_number()) {
                    download_speed +=
                        json_integer_field(torrent, "download_speed");
                    has_download_speed = true;
                } else if (torrent.contains("dlspeed") &&
                           torrent.at("dlspeed").is_number()) {
                    download_speed += json_integer_field(torrent, "dlspeed");
                    has_download_speed = true;
                }
                if (torrent.contains("upload_speed") &&
                    torrent.at("upload_speed").is_number()) {
                    upload_speed +=
                        json_integer_field(torrent, "upload_speed");
                    has_upload_speed = true;
                } else if (torrent.contains("upspeed") &&
                           torrent.at("upspeed").is_number()) {
                    upload_speed += json_integer_field(torrent, "upspeed");
                    has_upload_speed = true;
                }
                if (torrent.contains("dl_limit") &&
                    torrent.at("dl_limit").is_number()) {
                    download_limit += json_integer_field(torrent, "dl_limit");
                    has_download_limit = true;
                }
                if (torrent.contains("up_limit") &&
                    torrent.at("up_limit").is_number()) {
                    upload_limit += json_integer_field(torrent, "up_limit");
                    has_upload_limit = true;
                }
            }
        }
    }

    Json traffic;
    traffic["download_speed"] =
        has_download_speed ? Json(download_speed) : nullptr;
    traffic["upload_speed"] =
        has_upload_speed ? Json(upload_speed) : nullptr;
    traffic["downloaded"] =
        has_downloaded ? Json(downloaded) : nullptr;
    traffic["uploaded"] =
        has_uploaded ? Json(uploaded) : nullptr;
    traffic["download_limit"] =
        has_download_limit ? Json(download_limit) : nullptr;
    traffic["upload_limit"] =
        has_upload_limit ? Json(upload_limit) : nullptr;

    Json response;
    response["server"] =
        snapshot.contains("server") && snapshot.at("server").is_object()
            ? snapshot.at("server")
            : nullptr;
    if (!detail) {
        return json_response(200, response);
    }
    response["torrents"] = total;
    response["active"] = total - paused;
    response["paused"] = paused;
    response["downloading"] = downloading;
    response["uploading"] = uploading;
    response["errors"] = errors;
    response["category_counts"] = std::move(category_counts);
    response["tag_counts"] = std::move(tag_counts);
    response["traffic"] = std::move(traffic);
    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_categories(
    const contracts::HttpRequest&) {
    if (!read_model_) {
        return json_response(500, error_body("read model unavailable",
                                             "read_model_unavailable"));
    }

    const auto light = read_model_->state_light_view();
    Json snapshot = light.snapshot.is_object() ? light.snapshot : Json::object();

    Json categories = Json::object();
    if (const Json* raw = json_object_field(snapshot, "categories")) {
        for (auto it = raw->begin(); it != raw->end(); ++it) {
            Json path = nullptr;
            if ((*it).is_object() &&
                (*it).contains("save_path") &&
                (*it).at("save_path").is_string()) {
                path = (*it).at("save_path");
            } else if ((*it).is_string()) {
                path = (*it);
            }
            // Python's category response is exactly
            // {name: {"save_path": path}}; extra qB fields are not exposed.
            categories[it.key()] = Json{{"save_path", std::move(path)}};
        }
    } else if (const Json* raw = json_array_field(snapshot, "categories")) {
        for (const Json& name : *raw) {
            if (name.is_string()) {
                categories[name.get<std::string>()] =
                    Json{{"save_path", nullptr}};
            }
        }
    }

    {
        if (light.rows) {
            for (const contracts::Torrent& torrent : *light.rows) {
                if (torrent.category.empty() ||
                    categories.contains(torrent.category)) {
                    continue;
                }
                categories[torrent.category] = Json{{"save_path", nullptr}};
            }
        } else {
            const Json* paths = json_object_field(snapshot, "category_paths");
            const Json* torrents = json_array_field(snapshot, "torrents");
            if (torrents) {
                for (const Json& torrent : *torrents) {
                    if (!torrent.is_object()) continue;
                    const std::string category =
                        json_string_field(torrent, "category");
                    if (category.empty() ||
                        categories.contains(category)) continue;

                    Json path = nullptr;
                    if (paths && paths->contains(category) &&
                        paths->at(category).is_string()) {
                        path = paths->at(category).get<std::string>();
                    }
                    categories[category] = Json{{"save_path", std::move(path)}};
                }
            }

            if (const Json* names =
                    json_array_field(snapshot, "all_categories")) {
                for (const Json& name : *names) {
                    if (!name.is_string()) continue;
                    const std::string category = name.get<std::string>();
                    if (category.empty() || categories.contains(category))
                        continue;
                    Json path = nullptr;
                    if (paths && paths->contains(category) &&
                        paths->at(category).is_string()) {
                        path = paths->at(category).get<std::string>();
                    }
                    categories[category] = Json{{"save_path", std::move(path)}};
                }
            }
        }
    }

    return json_response(200, {{"categories", std::move(categories)}});
}

contracts::HttpResponse WebuiModule::handle_tags(
    const contracts::HttpRequest& request) {
    if (!read_model_) {
        return json_response(500, error_body("read model unavailable",
                                             "read_model_unavailable"));
    }

    bool exclude_auto = false;
    if (request.query.count("exclude_auto")) {
        if (!parse_bool_query(request.query.at("exclude_auto"),
                              exclude_auto)) {
            Json error = error_body(
                "Input should be a valid boolean, unable to interpret input",
                "bool_parsing");
            error["detail"] = Json::array({{
                {"loc", Json::array({"query", "exclude_auto"})},
                {"msg",
                 "Input should be a valid boolean, unable to interpret input"},
                {"type", "bool_parsing"},
            }});
            return json_response(422, error);
        }
    }

    const auto light = read_model_->state_light_view();
    Json snapshot = light.snapshot.is_object() ? light.snapshot : Json::object();

    std::set<std::string> tags;
    if (const Json* raw = json_array_field(snapshot, "tags")) {
        for (const Json& tag : *raw) {
            if (tag.is_string() && !tag.get<std::string>().empty()) {
                tags.insert(tag.get<std::string>());
            }
        }
    }

    if (light.rows) {
        for (const contracts::Torrent& torrent : *light.rows) {
            for (const std::string& tag : torrent.tags) {
                if (!tag.empty()) tags.insert(tag);
            }
        }
    } else {
        const Json* torrents = json_array_field(snapshot, "torrents");
        if (torrents) {
            for (const Json& torrent : *torrents) {
                if (!torrent.is_object()) continue;
                if (const Json* torrent_tags =
                        json_array_field(torrent, "tags")) {
                    for (const Json& tag : *torrent_tags) {
                        if (tag.is_string() && !tag.get<std::string>().empty()) {
                            tags.insert(tag.get<std::string>());
                        }
                    }
                }
            }
        }
    }

    AutoTagRules rules;
    if (const Json* managed =
            json_object_field(snapshot, "auto_managed_tags")) {
        if (const Json* exact = json_array_field(*managed, "exact")) {
            for (const Json& tag : *exact) {
                if (tag.is_string()) rules.exact.insert(tag.get<std::string>());
            }
        } else if (const Json* exact = json_array_field(*managed, "tags")) {
            for (const Json& tag : *exact) {
                if (tag.is_string()) rules.exact.insert(tag.get<std::string>());
            }
        }
        const Json* patterns = json_array_field(*managed, "patterns");
        if (!patterns) patterns = json_array_field(*managed, "regex");
        if (patterns) {
            for (const Json& pattern : *patterns) {
                if (!pattern.is_string()) continue;
                try {
                    rules.patterns.emplace_back(pattern.get<std::string>());
                } catch (const std::regex_error&) {
                    return json_response(
                        500,
                        error_body("invalid auto-managed tag pattern",
                                   "invalid_tag_pattern"));
                }
            }
        }
    } else {
        const contracts::WebJson tree = read_model_->config_tree();
        rules = build_auto_tag_rules(full_config_.get(), &tree);
    }

    Json result = Json::array();
    for (const std::string& tag : tags) {
        if (exclude_auto) {
            std::string regex_error;
            if (tag_is_auto_managed(tag, rules, regex_error)) continue;
            if (!regex_error.empty()) {
                return json_response(
                    500,
                    error_body("invalid auto-managed tag pattern: " +
                                   regex_error,
                               "invalid_tag_pattern"));
            }
        }
        result.push_back(tag);
    }

    return json_response(200, {{"tags", std::move(result)}});
}

contracts::HttpResponse WebuiModule::handle_speed_mode(
    const contracts::HttpRequest&) {
    if (!read_model_) {
        return json_response(500, error_body("read model unavailable",
                                             "read_model_unavailable"));
    }

    const auto light = read_model_->state_light_view();
    Json snapshot = light.snapshot.is_object() ? light.snapshot : Json::object();
    const Json* speed = json_object_field(snapshot, "speed");

    Json response;
    const bool curve_enabled =
        speed && speed->contains("curve_enabled") &&
                speed->at("curve_enabled").is_boolean()
            ? speed->at("curve_enabled").get<bool>()
            : false;
    response["curve_enabled"] = curve_enabled;
    response["curve_target"] =
        curve_enabled && speed ? curve_target_object(*speed) : nullptr;
    response["current"] =
        speed ? speed_limit_object(*speed, "current") : nullptr;

    if (speed && speed->contains("alt_on") &&
        speed->at("alt_on").is_boolean()) {
        response["alt_on"] = speed->at("alt_on").get<bool>();
    } else {
        response["alt_on"] = nullptr;
    }
    response["alt_current"] =
        speed ? speed_limit_object(*speed, "alt_current") : nullptr;

    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_unsupported_write(
    const contracts::HttpRequest& request,
    const std::string& command) {
    return handle_extension_route(request, command);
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

namespace {

bool is_unsigned_seq(const std::string& value, std::uint64_t& parsed) {
    if (value.empty()) return false;
    try {
        std::size_t used = 0;
        const long long signed_value = std::stoll(value, &used, 10);
        if (used != value.size()) return false;
        // Historical /api/errlog behavior treats a negative cursor as the
        // beginning of the ring; non-numeric and out-of-range values remain
        // invalid.
        parsed = signed_value < 0
                     ? 0
                     : static_cast<std::uint64_t>(signed_value);
    } catch (...) {
        return false;
    }
    return true;
}

bool is_hex_chars(const std::string& value, std::size_t length) {
    if (value.size() != length) return false;
    return std::all_of(value.begin(), value.end(), [](char ch) {
        return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
    });
}

bool is_valid_traffic_window(const std::string& window) {
    static const std::set<std::string> kWindows = {
        "1m", "5m", "30m", "3h", "6h", "12h", "24h",
        "3d", "7d", "30d", "6mo", "1y", "all"};
    return kWindows.count(window) != 0;
}

std::string traffic_path_suffix(const contracts::HttpRequest& request,
                                const std::string& prefix) {
    if (!request.path_params.empty()) return request.path_params.front();
    if (request.path.rfind(prefix, 0) != 0) return {};
    return request.path.substr(prefix.size());
}

contracts::WebJson empty_qb_series(const std::string& window) {
    contracts::WebJson body;
    body["points"] = contracts::WebJson::array();
    body["totals"] = contracts::WebJson::array();
    body["limits"] = contracts::WebJson::array();
    body["meta"] = {
        {"window", window},
        {"interval_s", nullptr},
        {"span_s", nullptr},
        {"sample_interval_s", nullptr},
        {"source", "qb"},
        {"stale", true},
        {"server_started_at", nullptr},
        {"available", false},
        {"data_source", "qb_traffic_v4_unavailable"},
        {"error_code", "qb_traffic_series_unavailable"},
        {"error",
         "C++ 构建未接入 qB 流量 v4 磁盘序列/活尾数据；未伪造时序点。"}};
    return body;
}

}  // namespace

contracts::HttpResponse WebuiModule::handle_errlog(
    const contracts::HttpRequest& request) {
    std::uint64_t cursor = 0;
    std::string cursor_code = "invalid_after";
    if (request.query.count("after")) {
        cursor_code = "invalid_after";
        if (!is_unsigned_seq(request.query.at("after"), cursor)) {
            return json_response(400,
                                 error_body("after 必须是非负整数序号",
                                            "invalid_after"));
        }
    } else if (request.query.count("last")) {
        // `last` 是增量游标的别名（响应中的 last 字段同语义）。
        cursor_code = "invalid_last";
        if (!is_unsigned_seq(request.query.at("last"), cursor)) {
            return json_response(400,
                                 error_body("last 必须是非负整数序号",
                                            "invalid_last"));
        }
    }

    if (options_.errlog_handler) return options_.errlog_handler(request);

    contracts::WebJson response;
    response["items"] = contracts::WebJson::array();
    response["last"] = 0;

    if (options_.error_events) {
        auto [events, last] = options_.error_events->since(cursor);
        for (const auto& event : events) {
            contracts::WebJson item;
            item["seq"] = event.seq;
            item["ts"] = event.ts;
            item["level"] = event.level;
            item["title"] = event.title;
            item["detail"] = event.detail;
            item["src"] = event.src;
            response["items"].push_back(std::move(item));
        }
        response["last"] = last;
    }
    return json_response(200, response);
}

contracts::HttpResponse WebuiModule::handle_traffic_status(
    const contracts::HttpRequest& request) {
    // 生产装配恒设 extension_handler(app.cpp: register_traffic_monitor_routes + dispatcher),
    // 故下方静态降级 body 只在「未接入扩展路由的降级构建」可达; 真值口径以 web_routes_traffic_monitor
    // 的 status_payload 为准, 这里不改 body 以免撞 webui 快照 fixture。
    if (options_.extension_handler) return options_.extension_handler(request);
    const bool global_provider =
        options_.traffic_source_provider == "global_traffic_monitor" ||
        options_.traffic_source_provider == "global_traffic_monitor_cpp";
    const bool enabled = options_.traffic_source_enabled && global_provider;

    contracts::WebJson body;
    body["enabled"] = enabled;
    body["state"] = enabled ? "not_running" : "not_installed";
    body["reachable"] = false;
    body["tool_url"] = "";
    body["token_path"] = "";
    body["version"] = nullptr;
    body["pid"] = nullptr;
    body["data_dir"] = "";
    body["autostart_registered"] = false;
    body["autostart_error"] =
        "global_traffic_monitor 安装/自启控制面未接入 C++ 构建";
    body["error"] = enabled
        ? "global_traffic_monitor agent 控制面未接入；当前仅暴露已有流量快照"
        : "traffic source disabled or provider is not global_traffic_monitor";
    body["retry_s"] = nullptr;
    body["claim_note"] = nullptr;
    body["status"] = nullptr;
    body["data_source"] =
        global_provider ? "agent_control_plane_unavailable"
                        : "traffic_source_provider_not_global";
    return json_response(200, body);
}

contracts::HttpResponse WebuiModule::handle_traffic_history(
    const contracts::HttpRequest&) {
    if (options_.traffic_history_handler) {
        return options_.traffic_history_handler({});
    }

    contracts::WebJson body;
    body["state"] = options_.traffic_source_enabled ? "stale" : "off";
    body["history"] = contracts::WebJson::array();
    body["data_source"] = "traffic_history_unavailable";
    body["error"] = "C++ 构建未接入 traffic_monitor 逐日历史发布口";
    return json_response(200, body);
}

contracts::HttpResponse WebuiModule::handle_traffic_qb(
    const contracts::HttpRequest& request) {
    const std::string window =
        request.query.count("window") ? request.query.at("window") : "24h";
    if (!is_valid_traffic_window(window)) {
        return json_response(
            400,
            error_body("window 须为 1m|5m|30m|3h|6h|12h|24h|3d|7d|30d|"
                       "6mo|1y|all",
                       "invalid_window"));
    }

    const bool torrent = request.path.find("/qb/torrent/") !=
                         std::string::npos;
    const bool group =
        !torrent && request.path.find("/qb/group/") != std::string::npos;

    if (torrent) {
        const std::string hash =
            traffic_path_suffix(request, "/api/traffic/qb/torrent/");
        if (!is_hex_chars(hash, 40)) {
            return json_response(400,
                                 error_body("种子哈希非法",
                                            "invalid_infohash"));
        }
    } else if (group) {
        const std::string key =
            traffic_path_suffix(request, "/api/traffic/qb/group/");
        if (!is_hex_chars(key, 32)) {
            return json_response(400,
                                 error_body("分组标识无效",
                                            "invalid_group_key"));
        }
        if (!options_.traffic_qb_handler) {
            // Python resolves a short key through the live group registry.
            // Without that registry, a syntactically valid key cannot be
            // proven absent or present; do not fabricate a group series.
            return json_response(
                404,
                error_body("分组已变更或分组流量数据源未接入，请刷新页面",
                           "group_not_found"));
        }
    }

    if (options_.traffic_qb_handler) {
        return options_.traffic_qb_handler(request);
    }
    return json_response(200, empty_qb_series(window));
}

contracts::HttpResponse WebuiModule::handle_traffic_stream(
    const contracts::HttpRequest& request) {
    if (options_.extension_handler) return options_.extension_handler(request);
    contracts::WebJson body = error_body(
        "C++ 构建尚未接入按 scope 的 qB 流量 SSE 事件总线；"
        "现有流量快照仍可通过历史/序列轮询读取",
        "traffic_stream_not_implemented");
    body["supported"] = false;
    body["command"] = "traffic_qb_stream";
    body["enqueued"] = false;
    return json_response(501, body);
}

contracts::HttpResponse WebuiModule::handle_transfer_targets(
    const contracts::HttpRequest&) {
    if (options_.transfer_targets_handler) {
        return options_.transfer_targets_handler({});
    }

    contracts::WebJson targets = contracts::WebJson::array();
    if (read_model_) {
        contracts::WebJson tree = read_model_->config_tree();
        if (tree.is_object()) {
            mask_sensitive_config(tree);
            const auto& transfer = tree["web"]["transfer"];
            if (transfer.is_object() && transfer.contains("targets") &&
                transfer.at("targets").is_array()) {
                targets = transfer.at("targets");
            }
        }
    }

    contracts::WebJson body;
    body["targets"] = std::move(targets);
    body["source"] = "masked_config_tree";
    body["masked"] = true;
    return json_response(200, body);
}

contracts::HttpResponse WebuiModule::handle_transfer_state(
    const contracts::HttpRequest& request) {
    if (options_.transfer_state_handler) {
        return options_.transfer_state_handler(request);
    }

    contracts::WebJson body;
    body["state"] = "idle";
    body["results"] = contracts::WebJson::object();
    body["updated_at"] = 0.0;
    body["last_batch"] = nullptr;
    body["progress"] = nullptr;
    body["batches"] = contracts::WebJson::array();
    body["available"] = false;
    body["data_source"] = "transfer_state_unavailable";
    body["error"] = "C++ 构建未接入 transfer 状态切片/批次快照";
    return json_response(200, body);
}

contracts::HttpResponse WebuiModule::handle_transfer_batches(
    const contracts::HttpRequest& request) {
    if (options_.transfer_batches_handler) {
        return options_.transfer_batches_handler(request);
    }

    contracts::WebJson body;
    body["batches"] = contracts::WebJson::array();
    body["last_batch"] = nullptr;
    body["progress"] = nullptr;
    body["available"] = false;
    body["data_source"] = "transfer_batch_history_unavailable";
    body["error"] =
        "C++ 传输模块仅保留最近批次；未暴露历史批次列表或进度事件流";
    return json_response(200, body);
}

namespace {

std::string json_scalar_text(const contracts::WebJson& value) {
    if (value.is_string()) return value.get<std::string>();
    if (value.is_boolean()) return value.get<bool>() ? "true" : "false";
    if (value.is_number_integer()) return std::to_string(value.get<long long>());
    if (value.is_number_float()) return std::to_string(value.get<double>());
    return {};
}

}  // namespace

contracts::HttpResponse WebuiModule::handle_transfer_write(
    const contracts::HttpRequest& request, bool run_batch) {
    contracts::WebJson body;
    try {
        body = contracts::WebJson::parse(
            request.body.empty() ? "{}" : request.body);
    } catch (...) {
        return json_response(400,
                             error_body("请求体必须是合法 JSON 对象",
                                        "invalid_json"));
    }
    if (!body.is_object()) {
        return json_response(400,
                             error_body("请求体必须是 JSON 对象",
                                        "invalid_transfer_request"));
    }

    const std::string target_id =
        body.contains("target_id") ? json_scalar_text(body.at("target_id"))
                                    : "";
    if (target_id.empty()) {
        return json_response(400,
                             error_body("target_id 不能为空",
                                        "invalid_transfer_target"));
    }

    bool target_exists = false;
    bool target_enabled = false;
    if (full_config_) {
        for (const auto& target : full_config_->web.transfer.targets) {
            if (target.name == target_id) {
                target_exists = true;
                target_enabled = target.enabled;
                break;
            }
        }
    }
    // The run command requires an enabled target; the test command only
    // requires the target to exist (mirrors Python `_find_target`).
    if (!target_exists || (run_batch && !target_enabled)) {
        return json_response(400,
                             error_body("转移目标不存在或未启用: " + target_id,
                                        "transfer_target_unavailable"));
    }

    if (run_batch) {
        if (!body.contains("hashes") || !body.at("hashes").is_array()) {
            return json_response(400,
                                 error_body("hashes 必须是字符串数组",
                                            "invalid_transfer_hashes"));
        }
        std::set<std::string> seen;
        std::vector<std::string> hashes;
        for (const auto& item : body.at("hashes")) {
            if (!item.is_string()) {
                return json_response(
                    400,
                    error_body("hashes 中每个元素必须是种子哈希字符串",
                                "invalid_transfer_hashes"));
            }
            std::string hash = item.get<std::string>();
            while (!hash.empty() &&
                   std::isspace(static_cast<unsigned char>(hash.front()))) {
                hash.erase(hash.begin());
            }
            while (!hash.empty() &&
                   std::isspace(static_cast<unsigned char>(hash.back()))) {
                hash.pop_back();
            }
            if (!hash.empty() && seen.insert(hash).second) {
                hashes.push_back(hash);
            }
        }
        if (hashes.empty()) {
            return json_response(400,
                                 error_body("hashes 不能为空",
                                            "invalid_transfer_hashes"));
        }
    }

    const std::string command =
        run_batch ? "transfer_run" : "transfer_test";
    return handle_extension_route(
        request, command,
        "转移执行/测试命令尚未接入主循环命令映射；HTTP 线程未直接修改传输状态，"
        "也未将该请求加入命令队列");
}

void WebuiModule::record_http_failure(
    const contracts::HttpRequest& request,
    const contracts::HttpResponse& response) const {
    if (!options_.error_events || response.status < 500) return;

    std::string query;
    for (const auto& [key, value] : request.query) {
        if (!query.empty()) query.push_back('&');
        query += key;
        query.push_back('=');
        query += value;
    }
    std::string detail = request.method + " " + request.path;
    if (!query.empty()) detail += "?" + query;
    if (!response.body.empty()) {
        detail += " -> " + response.body;
    }
    options_.error_events->append(
        "ERROR", "HTTP " + std::to_string(response.status), detail, "webui");
}

contracts::HttpResponse WebuiModule::write_route_not_implemented(
    const std::string& command,
    const std::string& detail) const {
    contracts::WebJson body = error_body(
        detail.empty()
            ? "this write route is not implemented by the C++ build yet"
            : detail,
        "write_route_not_implemented");
    body["supported"] = false;
    body["enqueued"] = false;
    body["command_id"] = nullptr;
    body["command"] = command;
    return json_response(501, body);
}

contracts::HttpResponse WebuiModule::handle_extension_route(
    const contracts::HttpRequest& request,
    const std::string& command,
    const std::string& detail) {
    if (options_.extension_handler) return options_.extension_handler(request);
    return write_route_not_implemented(command, detail);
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
        std::string code =
            result.result.is_object() ? result.result.value("code", "") : "";
        if (code.empty() && result.result.is_object())
            code = result.result.value("error_code", "");
        if (!code.empty()) body["code"] = code;
        else if (body.contains("error_code")) body["code"] = body.at("error_code");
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

bool WebuiModule::has_valid_bearer_token(
    const contracts::HttpRequest& request) const {
    const auto auth_it = request.headers.find("authorization");
    if (auth_it == request.headers.end() ||
        auth_it->second.rfind("Bearer ", 0) != 0) {
        return false;
    }
    std::string token = auth_it->second.substr(7);
    while (!token.empty() && (token.front() == ' ' || token.front() == '\t')) {
        token.erase(token.begin());
    }
    while (!token.empty() && (token.back() == ' ' || token.back() == '\t')) {
        token.pop_back();
    }
    return !token.empty() && !config_.token.empty() &&
           constant_time_equal(token, config_.token);
}

std::optional<contracts::HttpResponse> WebuiModule::authorize(
    const contracts::HttpRequest& request) {
    // Only a valid Bearer token (or a successfully consumed SSE ticket, which
    // returns before this guard) may bypass the Host/Origin CSRF gate.  A
    // forged Authorization header or bogus ticket query must never do so,
    // because the loopback + skip_local_verify branch below authenticates by
    // loopback alone.
    const bool presented_credentials = has_valid_bearer_token(request);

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

    if (!has_valid_bearer_token(request)) {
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
