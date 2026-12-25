#include "auto_qb/webui/module.hpp"

#include <algorithm>
#include <chrono>
#include <cctype>
#include <random>
#include <set>
#include <utility>

#include "auto_qb/version.hpp"

namespace auto_qb::webui {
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

void WebuiModule::register_routes() {
    server_->add_route("GET", "/healthz",
                       [this](const contracts::HttpRequest&) { return handle_version(); });
    server_->add_route("GET", "/api/health",
                       [this](const contracts::HttpRequest&) { return handle_version(); });
    server_->add_route("GET", "/api/version",
                       [this](const contracts::HttpRequest&) { return handle_version(); });
    server_->add_route("GET", "/api/status",
                       [this](const contracts::HttpRequest& request) {
                           return handle_status(request);
                       });
    server_->add_route("GET", "/api/state",
                       [this](const contracts::HttpRequest& request) {
                           return handle_state(request);
                       });
    server_->add_route("GET", "/api/system",
                       [this](const contracts::HttpRequest&) {
                           return json_response(200, read_model_->system_info());
                       });
    server_->add_route("GET", "/api/config/public",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_public(request);
                       });
    server_->add_route("GET", "/api/webui/flags",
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
    server_->add_route("GET", "/api/config",
                       [this](const contracts::HttpRequest&) {
                           return handle_config_get({});
                       });
    server_->add_route("PUT", "/api/config",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_put(request);
                       });
    server_->add_route("POST", "/api/config/reload",
                       [this](const contracts::HttpRequest& request) {
                           return handle_config_reload(request);
                       });
    server_->add_route("POST", "/api/commands",
                       [this](const contracts::HttpRequest& request) {
                           return handle_commands_post(request);
                       });
    server_->add_route("GET", R"(/api/cmd/([^/]+))",
                       [this](const contracts::HttpRequest& request) {
                           return handle_command_result(request);
                       },
                       true);
    server_->add_route("POST", "/api/events/ticket",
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
