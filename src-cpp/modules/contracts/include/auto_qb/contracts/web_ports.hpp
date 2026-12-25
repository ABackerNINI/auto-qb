#pragma once

#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>

#include <nlohmann/json.hpp>

#include "auto_qb/contracts/config_views.hpp"

namespace auto_qb::contracts {

using WebJson = nlohmann::ordered_json;

struct WebCommand {
    std::string id;
    std::string type;
    WebJson payload;
    double enqueued_at = 0.0;
};

struct WebCommandResult {
    std::string id;
    std::string status = "completed";  // queued | pending | completed | failed
    WebJson result;
    std::string error;
    double updated_at = 0.0;
};

// HTTP threads only read immutable published views. The main loop owns the
// mutable domain state and publishes a complete JSON snapshot.
class WebReadModelPort {
public:
    virtual ~WebReadModelPort() = default;
    virtual WebJson state_snapshot() = 0;
    virtual WebJson public_config() = 0;
    virtual WebJson config_tree() = 0;
    virtual WebJson system_info() = 0;

    // Monotonic group/state revision used by HTTP caching and delta windows.
    // Implementations without a domain revision can return 0; the WebUI then
    // derives a revision from the published JSON when possible.
    virtual std::int64_t state_revision() { return 0; }

    // Explicitly invalidates a cached revision after a local command mutates
    // domain state without a qB sync revision increment.
    virtual void invalidate_state() {}

    // Hot-reloaded configuration can update read models without reconstructing
    // the torrent/sync dependencies.
    virtual void set_config(std::shared_ptr<const ConfigView>) {}
};

// Commands are encoded on HTTP threads and consumed by the main loop.
class WebCommandPort {
public:
    virtual ~WebCommandPort() = default;
    virtual std::string submit(const std::string& type,
                               const WebJson& payload,
                               double now = 0.0) = 0;
    virtual std::optional<WebCommand> take_pending() = 0;
    virtual void complete(const std::string& id,
                          const WebJson& result,
                          const std::string& error = {},
                          double now = 0.0) = 0;
    virtual WebCommandResult result_for(const std::string& id) const = 0;
};

}  // namespace auto_qb::contracts
